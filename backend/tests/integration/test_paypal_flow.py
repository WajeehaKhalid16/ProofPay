"""Gateway-authorized invoices in PayPal Sandbox (Phase 6), against a mocked PayPal HTTP API."""

import pytest

from app.db import get_connection
from tests.conftest import approve_agreement, make_project

_n = 0


def url(project, suffix=""):
    return f"/api/projects/{project['id']}/payments{suffix}"


def authorize(client, project, version, amount="250.00", i=0, role="freelancer"):
    global _n
    _n += 1
    body = {
        "milestone_id": version["snapshot"]["terms"]["milestones"][i]["milestone_id"],
        "amount": amount,
        "currency": "USD",
        "payee_participant_id": project["participant_ids"]["client"],
        "idempotency_key": f"flow-key-{_n:06d}",
    }
    return client.post(url(project, "/requests"), json=body, headers=project["auth"][role]).json()


def submit(client, project, op_id, role="freelancer"):
    return client.post(url(project, f"/invoices/{op_id}/submit"), json={"confirm": True}, headers=project["auth"][role])


def test_allow_creates_and_sends_exactly_one_invoice(client, project, paypal):
    v = approve_agreement(client, project)
    decision = authorize(client, project, v)
    r = submit(client, project, decision["operation"]["id"])
    assert r.status_code == 200, r.text
    op = r.json()
    assert op["state"] == "SENT" and op["paypal_invoice_id"] == "INV2-TEST-0001"
    assert op["recipient_view_url"].startswith("https://www.sandbox.paypal.com/")
    assert op["sent_at"] and op["paypal_created_at"]
    assert paypal.count("POST", "/v2/invoicing/invoices") == 2  # one create + one send (/send)
    assert len(paypal.invoices) == 1
    # The PayPal invoice uses the approved values only.
    sent = paypal.invoices["INV2-TEST-0001"]
    assert sent["items"][0]["unit_amount"] == {"currency_code": "USD", "value": "250.00"}
    assert sent["primary_recipients"][0]["billing_info"]["email_address"] == "client@example.com"
    assert sent["detail"]["invoice_number"] == op["invoice_number"] and len(op["invoice_number"]) <= 25
    assert v["content_hash"][:16] in sent["detail"]["note"]
    events = [e["event"] for e in client.get(url(project, f"/invoices/{op['id']}")).json()["events"]]
    assert events == ["gateway_allow", "create_started", "created", "send_started", "sent"]


def test_submitting_again_does_not_create_a_second_invoice(client, project, paypal):
    v = approve_agreement(client, project)
    op_id = authorize(client, project, v)["operation"]["id"]
    submit(client, project, op_id)
    again = submit(client, project, op_id)
    assert again.status_code == 409
    assert len(paypal.invoices) == 1


def test_block_never_calls_paypal(client, project, paypal):
    v = approve_agreement(client, project)
    blocked = authorize(client, project, v, amount="9999")
    assert blocked["decision"] == "BLOCK" and blocked["operation"] is None
    assert paypal.calls == []


def test_client_cannot_create_or_cancel_invoices(client, project, paypal):
    v = approve_agreement(client, project)
    op_id = authorize(client, project, v)["operation"]["id"]
    assert submit(client, project, op_id, role="client").status_code == 403
    r = client.post(url(project, f"/invoices/{op_id}/cancel"), json={"confirm": True}, headers=project["auth"]["client"])
    assert r.status_code == 403
    assert paypal.calls == []


def test_submit_requires_confirmation_and_a_real_operation(client, project, paypal):
    v = approve_agreement(client, project)
    op_id = authorize(client, project, v)["operation"]["id"]
    assert client.post(url(project, f"/invoices/{op_id}/submit"), json={}).status_code == 422
    assert client.post(url(project, f"/invoices/{'0' * 32}/submit"), json={"confirm": True}).status_code == 404
    assert paypal.calls == []


def test_missing_credentials_fail_clearly_and_keep_the_reservation(client, project):
    v = approve_agreement(client, project)
    op_id = authorize(client, project, v)["operation"]["id"]
    r = submit(client, project, op_id)
    assert r.status_code == 503 and r.json()["error"]["code"] == "PAYPAL_NOT_CONFIGURED"
    assert "PAYPAL_CLIENT_ID" in r.json()["error"]["message"]
    op = client.get(url(project, f"/invoices/{op_id}")).json()
    assert op["state"] == "AUTHORIZED" and op["paypal_invoice_id"] is None  # no fake success
    status = client.get("/api/paypal/status").json()
    assert status["configured"] is False and status["environment"] == "sandbox"


def test_definite_create_failure_marks_failed_and_releases(client, project, paypal):
    v = approve_agreement(client, project)
    op_id = authorize(client, project, v)["operation"]["id"]
    paypal.fail_next("POST", "/v2/invoicing/invoices", "400")
    op = submit(client, project, op_id).json()
    assert op["state"] == "FAILED" and op["reserves_funds"] is False
    assert op["error_code"] == "INJECTED" and "debug id dbg1" in op["error_message"]
    assert authorize(client, project, v)["decision"] == "ALLOW"  # the milestone is free again


def test_timeout_after_create_is_reconciled_not_repeated(client, project, paypal):
    v = approve_agreement(client, project)
    op_id = authorize(client, project, v)["operation"]["id"]
    paypal.fail_next("POST", "/v2/invoicing/invoices", "timeout_after")  # PayPal created it; reply lost
    op = submit(client, project, op_id).json()
    assert op["state"] == "UNKNOWN" and op["reserves_funds"] is True and op["error_code"] == "PAYPAL_TIMEOUT"
    # The reservation stays, so the milestone cannot be invoiced again meanwhile.
    assert authorize(client, project, v)["reason_code"] == "MILESTONE_ALREADY_BILLED"
    retried = submit(client, project, op_id).json()
    assert retried["state"] == "SENT"
    assert len(paypal.invoices) == 1  # reconciled by invoice number, never created twice
    assert paypal.count("POST", "/v2/invoicing/search-invoices") == 1
    events = [e["event"] for e in client.get(url(project, f"/invoices/{op_id}")).json()["events"]]
    assert "create_uncertain" in events and "reconciled_found" in events


def test_timeout_before_create_reconciles_then_creates_once(client, project, paypal):
    v = approve_agreement(client, project)
    op_id = authorize(client, project, v)["operation"]["id"]
    paypal.fail_next("POST", "/v2/invoicing/invoices", "timeout_before")
    assert submit(client, project, op_id).json()["state"] == "UNKNOWN"
    op = submit(client, project, op_id).json()
    assert op["state"] == "SENT" and len(paypal.invoices) == 1
    assert "reconciled_not_found" in [e["event"] for e in client.get(url(project, f"/invoices/{op_id}")).json()["events"]]


def test_server_error_on_create_is_treated_as_uncertain(client, project, paypal):
    v = approve_agreement(client, project)
    op_id = authorize(client, project, v)["operation"]["id"]
    paypal.fail_next("POST", "/v2/invoicing/invoices", "500")
    assert submit(client, project, op_id).json()["state"] == "UNKNOWN"


def test_send_failure_keeps_draft_and_can_be_retried(client, project, paypal):
    v = approve_agreement(client, project)
    op_id = authorize(client, project, v)["operation"]["id"]
    paypal.fail_next("POST", "/v2/invoicing/invoices/INV2-TEST-0001/send", "500")
    paypal.fail_next("GET", "/v2/invoicing/invoices/INV2-TEST-0001", "500")
    op = submit(client, project, op_id).json()
    assert op["state"] == "CREATED" and op["error_message"]
    assert submit(client, project, op_id).json()["state"] == "SENT"
    assert len(paypal.invoices) == 1


def test_send_timeout_after_success_is_confirmed_by_lookup(client, project, paypal):
    v = approve_agreement(client, project)
    op_id = authorize(client, project, v)["operation"]["id"]
    paypal.fail_next("POST", "/v2/invoicing/invoices/INV2-TEST-0001/send", "timeout_after")
    op = submit(client, project, op_id).json()
    assert op["state"] == "SENT"
    assert paypal.count("POST", "/v2/invoicing/invoices/INV2-TEST-0001/send") == 1


def test_status_sync_shows_paid_only_when_paypal_says_so(client, project, paypal):
    v = approve_agreement(client, project)
    op_id = authorize(client, project, v)["operation"]["id"]
    submit(client, project, op_id)
    assert client.post(url(project, f"/invoices/{op_id}/refresh")).json()["state"] == "SENT"
    paypal.mark_paid("INV2-TEST-0001")
    synced = client.post(url(project, f"/invoices/{op_id}/refresh"), headers=project["auth"]["client"]).json()
    assert synced["state"] == "PAID" and synced["paypal_status"] == "PAID" and synced["last_synced_at"]
    r = client.post(url(project, f"/invoices/{op_id}/cancel"), json={"confirm": True})
    assert r.status_code == 409  # paid invoices cannot be cancelled


def test_cancel_sent_invoice_releases_reservation(client, project, paypal):
    v = approve_agreement(client, project)
    op_id = authorize(client, project, v)["operation"]["id"]
    submit(client, project, op_id)
    r = client.post(url(project, f"/invoices/{op_id}/cancel"), json={"confirm": True})
    assert r.status_code == 200 and r.json()["state"] == "CANCELLED"
    assert paypal.invoices["INV2-TEST-0001"]["status"] == "CANCELLED"
    assert paypal.count("POST", "/v2/invoicing/invoices/INV2-TEST-0001/cancel") == 1
    assert authorize(client, project, v)["decision"] == "ALLOW"


def test_cancel_draft_deletes_it_at_paypal(client, project, paypal):
    v = approve_agreement(client, project)
    op_id = authorize(client, project, v)["operation"]["id"]
    paypal.fail_next("POST", "/v2/invoicing/invoices/INV2-TEST-0001/send", "400")
    assert submit(client, project, op_id).json()["state"] == "CREATED"
    assert client.post(url(project, f"/invoices/{op_id}/cancel"), json={"confirm": True}).json()["state"] == "CANCELLED"
    assert paypal.count("DELETE", "/v2/invoicing/invoices/INV2-TEST-0001") == 1


def test_paypal_cancellation_seen_by_sync_releases_reservation(client, project, paypal):
    v = approve_agreement(client, project)
    op_id = authorize(client, project, v)["operation"]["id"]
    submit(client, project, op_id)
    paypal.invoices["INV2-TEST-0001"]["status"] = "CANCELLED"
    assert client.post(url(project, f"/invoices/{op_id}/refresh")).json()["state"] == "CANCELLED"
    assert authorize(client, project, v)["decision"] == "ALLOW"


def test_stale_in_flight_operation_is_reconciled(client, project, paypal, test_settings):
    v = approve_agreement(client, project)
    op_id = authorize(client, project, v)["operation"]["id"]
    with get_connection(test_settings.resolved_database_path) as conn:
        conn.execute("UPDATE invoice_operations SET state = 'CREATING', updated_at = '2000-01-01T00:00:00Z' WHERE id = ?", (op_id,))
    op = submit(client, project, op_id).json()
    assert op["state"] == "SENT" and len(paypal.invoices) == 1
    assert "stale_in_flight" in [e["event"] for e in client.get(url(project, f"/invoices/{op_id}")).json()["events"]]


def test_in_progress_operation_is_not_submitted_twice(client, project, paypal, test_settings):
    v = approve_agreement(client, project)
    op_id = authorize(client, project, v)["operation"]["id"]
    with get_connection(test_settings.resolved_database_path) as conn:
        conn.execute("UPDATE invoice_operations SET state = 'CREATING', updated_at = strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE id = ?", (op_id,))
    r = submit(client, project, op_id)
    assert r.status_code == 409 and r.json()["error"]["code"] == "OPERATION_IN_PROGRESS"
    assert paypal.calls == []


def test_paypal_invoice_for_another_operation_is_not_adopted(client, project, paypal):
    v = approve_agreement(client, project)
    op_id = authorize(client, project, v)["operation"]["id"]
    paypal.fail_next("POST", "/v2/invoicing/invoices", "timeout_before")
    submit(client, project, op_id)
    # Someone else's invoice happens to exist at PayPal; the search must match the exact number.
    paypal.invoices["INV2-OTHER"] = {"id": "INV2-OTHER", "status": "SENT", "detail": {"invoice_number": "PP-somebody-else"}}
    op = submit(client, project, op_id).json()
    assert op["paypal_invoice_id"] != "INV2-OTHER"


def test_reused_paypal_invoice_id_leaves_operation_unknown_not_stuck(client, project, paypal):
    # Found in the Phase 8 live run: a PayPal test server that restarted handed out an id already
    # linked to another operation. That used to be a 500 and left the operation in CREATING.
    v = approve_agreement(client, project)
    first = authorize(client, project, v, i=0)["operation"]["id"]
    assert submit(client, project, first).json()["paypal_invoice_id"] == "INV2-TEST-0001"
    paypal._n = 0  # the next invoice PayPal creates gets INV2-TEST-0001 again
    second = authorize(client, project, v, i=1)["operation"]["id"]
    r = submit(client, project, second)
    assert r.status_code == 200, r.text
    op = r.json()
    assert op["state"] == "UNKNOWN" and op["error_code"] == "PAYPAL_ID_CONFLICT"
    assert op["paypal_invoice_id"] is None and op["reserves_funds"] is True
    # Reconciling finds PayPal's invoice but still refuses to link the claimed id, with a clear error.
    again = submit(client, project, second)
    assert again.status_code == 502 and again.json()["error"]["code"] == "PAYPAL_ID_CONFLICT"
    detail = client.get(url(project, f"/invoices/{second}")).json()
    assert detail["state"] == "UNKNOWN"
    assert client.get(url(project, f"/invoices/{first}")).json()["paypal_invoice_id"] == "INV2-TEST-0001"


def test_mismatched_invoice_from_create_is_not_adopted(client, project, paypal):
    v = approve_agreement(client, project)
    op_id = authorize(client, project, v)["operation"]["id"]
    real = paypal._handle

    def wrong_number(method, path, headers, data):
        status, body = real(method, path, headers, data)
        if method == "POST" and path == "/v2/invoicing/invoices":
            import json
            inv = json.loads(body)
            inv["detail"]["invoice_number"] = "PP-not-this-one"
            return status, json.dumps(inv).encode()
        return status, body

    paypal._handle = wrong_number
    op = submit(client, project, op_id).json()
    assert op["state"] == "UNKNOWN" and op["error_code"] == "PAYPAL_MISMATCH" and op["paypal_invoice_id"] is None


def test_project_isolation_for_invoices(client, project, paypal):
    v = approve_agreement(client, project)
    op_id = authorize(client, project, v)["operation"]["id"]
    other = make_project(client, title="Other")
    h = other["auth"]["freelancer"]
    for action in ("submit", "cancel"):
        assert client.post(url(project, f"/invoices/{op_id}/{action}"), json={"confirm": True}, headers=h).status_code == 404
    assert client.post(url(project, f"/invoices/{op_id}/refresh"), headers=h).status_code == 404
    assert client.post(url(other, f"/invoices/{op_id}/submit"), json={"confirm": True}, headers=h).status_code == 404
    assert paypal.calls == []


@pytest.fixture
def sent_invoice(client, project, paypal):
    v = approve_agreement(client, project)
    op_id = authorize(client, project, v)["operation"]["id"]
    submit(client, project, op_id)
    return op_id


SIG = {
    "PAYPAL-AUTH-ALGO": "SHA256withRSA",
    "PAYPAL-CERT-URL": "https://api-m.sandbox.paypal.com/v1/notifications/certs/CERT-1",
    "PAYPAL-TRANSMISSION-ID": "tx-1",
    "PAYPAL-TRANSMISSION-SIG": "sig",
    "PAYPAL-TRANSMISSION-TIME": "2026-11-11T00:00:00Z",
}


def event(event_id="WH-EVT-1", status="PAID"):
    return {"id": event_id, "event_type": "INVOICING.INVOICE.PAID", "resource": {"invoice": {"id": "INV2-TEST-0001", "status": status}}}


def test_verified_webhook_syncs_from_paypal_not_payload(client, project, paypal, sent_invoice):
    paypal.mark_paid("INV2-TEST-0001")
    r = client.post("/api/paypal/webhook", json=event(status="REFUNDED"), headers=SIG)
    assert r.status_code == 200 and r.json()["status"] == "processed"
    op = client.get(url(project, f"/invoices/{sent_invoice}")).json()
    assert op["state"] == "PAID" and op["paypal_status"] == "PAID"  # read from PayPal, not the payload's REFUNDED
    assert paypal.count("POST", "/v1/notifications/verify-webhook-signature") == 1


def test_invalid_webhook_signature_is_rejected(client, project, paypal, sent_invoice):
    paypal.webhook_verified = False
    paypal.mark_paid("INV2-TEST-0001")
    r = client.post("/api/paypal/webhook", json=event(), headers=SIG)
    assert r.status_code == 400 and r.json()["error"]["code"] == "WEBHOOK_SIGNATURE_INVALID"
    assert client.get(url(project, f"/invoices/{sent_invoice}")).json()["state"] == "SENT"
    missing = client.post("/api/paypal/webhook", json=event())
    assert missing.status_code == 400 and missing.json()["error"]["code"] == "WEBHOOK_SIGNATURE_MISSING"


def test_duplicate_webhook_event_is_ignored(client, project, paypal, sent_invoice):
    paypal.mark_paid("INV2-TEST-0001")
    assert client.post("/api/paypal/webhook", json=event(), headers=SIG).json()["status"] == "processed"
    gets_before = paypal.count("GET", "/v2/invoicing/invoices/")
    again = client.post("/api/paypal/webhook", json=event(), headers=SIG)
    assert again.json()["status"] == "duplicate"
    assert paypal.count("GET", "/v2/invoicing/invoices/") == gets_before


def test_webhook_needs_configuration(client, project):
    from app.paypal.client import PayPalClient
    from app.paypal.config import PayPalConfig
    from tests.fake_paypal import BASE, FakePayPal

    client.app.state.paypal_client = PayPalClient(PayPalConfig(BASE, "test-client", "test-secret", 5, None, True), transport=FakePayPal())
    r = client.post("/api/paypal/webhook", json=event(), headers=SIG)
    assert r.status_code == 503 and r.json()["error"]["code"] == "WEBHOOK_NOT_CONFIGURED"
    client.app.state.paypal_client = None
