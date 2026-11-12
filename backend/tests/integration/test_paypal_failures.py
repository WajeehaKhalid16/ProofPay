"""PayPal failure and recovery paths, against the mocked PayPal HTTP API (never a real call).

These complement test_paypal_flow.py: credentials, rate limits, network failures, duplicate
invoice numbers, mismatched PayPal answers, and failed status or cancel calls.
"""

from tests.conftest import approve_agreement
from tests.integration.test_paypal_flow import authorize, submit, url


def detail(client, project, op_id):
    return client.get(url(project, f"/invoices/{op_id}"), headers=project["auth"]["freelancer"]).json()


def remaining(client, project):
    return client.get(url(project, "/balances"), headers=project["auth"]["freelancer"]).json()["remaining"]


def test_rejected_credentials_keep_the_authorization_usable(client, project, paypal):
    v = approve_agreement(client, project)
    op_id = authorize(client, project, v)["operation"]["id"]
    paypal.secret = "rotated-secret"  # PayPal now rejects the configured secret
    op = submit(client, project, op_id).json()
    assert op["state"] == "AUTHORIZED" and op["paypal_invoice_id"] is None
    assert "rejected the Sandbox credentials" in op["error_message"]
    assert "rotated-secret" not in str(op) and "test-secret" not in str(op)
    assert len(paypal.invoices) == 0 and op["reserves_funds"] is True
    paypal.secret = "test-secret"  # credentials fixed: the same operation goes through, once
    assert submit(client, project, op_id).json()["state"] == "SENT"
    assert len(paypal.invoices) == 1


def test_rate_limit_on_create_is_retryable_and_creates_once(client, project, paypal):
    v = approve_agreement(client, project)
    op_id = authorize(client, project, v)["operation"]["id"]
    paypal.fail_next("POST", "/v2/invoicing/invoices", "429")
    op = submit(client, project, op_id).json()
    assert op["state"] == "AUTHORIZED" and op["error_code"] == "RATE_LIMIT_REACHED"
    assert submit(client, project, op_id).json()["state"] == "SENT"
    assert len(paypal.invoices) == 1


def test_connection_failure_is_uncertain_and_keeps_the_reservation(client, project, paypal):
    v = approve_agreement(client, project)
    before = remaining(client, project)
    op_id = authorize(client, project, v)["operation"]["id"]
    paypal.fail_next("POST", "/v2/invoicing/invoices", "network")
    op = submit(client, project, op_id).json()
    assert op["state"] == "UNKNOWN" and op["reserves_funds"] is True
    assert remaining(client, project) != before  # still reserved
    # The retry reconciles first (search), finds nothing, then creates exactly one invoice.
    assert submit(client, project, op_id).json()["state"] == "SENT"
    assert paypal.count("POST", "/v2/invoicing/search-invoices") == 1 and len(paypal.invoices) == 1


def test_duplicate_invoice_number_is_reconciled_not_failed(client, project, paypal):
    # The first create succeeded at PayPal but the answer was lost, and PayPal's search has not
    # caught up yet: the retry is refused as a duplicate. That must not release the reservation.
    v = approve_agreement(client, project)
    op_id = authorize(client, project, v)["operation"]["id"]
    paypal.fail_next("POST", "/v2/invoicing/invoices", "timeout_after")
    assert submit(client, project, op_id).json()["state"] == "UNKNOWN"
    paypal.by_request_id.clear()  # PayPal no longer deduplicates by request id
    real_handle = paypal._handle
    lagging = {"on": True}

    def handle(method, path, headers, data):
        if lagging["on"] and path == "/v2/invoicing/search-invoices":
            return 200, b'{"items": [], "total_items": 0}'
        return real_handle(method, path, headers, data)

    paypal._handle = handle
    op = submit(client, project, op_id).json()
    assert op["state"] == "UNKNOWN" and op["reserves_funds"] is True
    assert "DUPLICATE_INVOICE_NUMBER" in op["error_message"]
    lagging["on"] = False
    op = submit(client, project, op_id).json()
    assert op["state"] == "SENT" and len(paypal.invoices) == 1


def test_currency_mismatch_in_create_response_is_not_adopted(client, project, paypal):
    v = approve_agreement(client, project)
    op_id = authorize(client, project, v)["operation"]["id"]
    real_handle = paypal._handle

    def handle(method, path, headers, data):
        status, body = real_handle(method, path, headers, data)
        if method == "POST" and path == "/v2/invoicing/invoices":
            body = body.replace(b'"currency_code": "USD"', b'"currency_code": "EUR"')
        return status, body

    paypal._handle = handle
    op = submit(client, project, op_id).json()
    assert op["state"] == "UNKNOWN" and op["error_code"] == "PAYPAL_MISMATCH" and op["paypal_invoice_id"] is None
    assert paypal.count("POST", "/v2/invoicing/invoices/") == 0  # never sent


def test_amount_changed_at_paypal_is_rejected_on_sync(client, project, paypal):
    v = approve_agreement(client, project)
    op_id = authorize(client, project, v)["operation"]["id"]
    op = submit(client, project, op_id).json()
    paypal.invoices[op["paypal_invoice_id"]]["amount"]["value"] = "700.00"
    paypal.invoices[op["paypal_invoice_id"]]["status"] = "PAID"
    r = client.post(url(project, f"/invoices/{op_id}/refresh"), headers=project["auth"]["client"])
    assert r.status_code == 502 and r.json()["error"]["code"] == "PAYPAL_MISMATCH"
    after = detail(client, project, op_id)
    assert after["state"] == "SENT" and after["paypal_status"] == "SENT"  # PAID was not adopted
    assert after["events"][-1]["event"] == "sync_rejected"


def test_status_retrieval_failure_invents_no_status(client, project, paypal):
    v = approve_agreement(client, project)
    op_id = authorize(client, project, v)["operation"]["id"]
    before = submit(client, project, op_id).json()
    paypal.fail_next("GET", "/v2/invoicing/invoices/", "500")
    r = client.post(url(project, f"/invoices/{op_id}/refresh"), headers=project["auth"]["client"])
    assert r.status_code == 502 and r.json()["error"]["code"] == "PAYPAL_ERROR"
    after = detail(client, project, op_id)
    assert (after["state"], after["paypal_status"], after["last_synced_at"]) == (
        before["state"], before["paypal_status"], before["last_synced_at"])


def test_cancel_failure_keeps_the_invoice_and_reservation(client, project, paypal):
    v = approve_agreement(client, project)
    op_id = authorize(client, project, v)["operation"]["id"]
    op = submit(client, project, op_id).json()
    paypal.fail_next("POST", f"/v2/invoicing/invoices/{op['paypal_invoice_id']}/cancel", "500")
    r = client.post(url(project, f"/invoices/{op_id}/cancel"), json={"confirm": True}, headers=project["auth"]["freelancer"])
    assert r.status_code == 502
    after = detail(client, project, op_id)
    assert after["state"] == "SENT" and after["reserves_funds"] is True
    assert paypal.invoices[op["paypal_invoice_id"]]["status"] == "SENT"
    assert after["events"][-1]["event"] == "cancel_failed"


def test_blocked_requests_send_nothing_to_paypal(client, project, paypal):
    v = approve_agreement(client, project)
    status = lambda: client.get("/api/paypal/status").json()  # noqa: E731
    assert status()["target"] == "local_test_server" and status()["api_calls"] == 0
    for amount in ("700.00", "250.01"):  # above the total, above the milestone
        assert authorize(client, project, v, amount=amount)["decision"] == "BLOCK"
    allowed = authorize(client, project, v)
    assert allowed["decision"] == "ALLOW"
    assert status()["api_calls"] == 0 and paypal.calls == []  # neither BLOCK nor ALLOW calls PayPal
    submit(client, project, allowed["operation"]["id"])
    assert status()["api_calls"] == len(paypal.calls) == 3  # token, create, send


def test_audit_records_which_api_was_called(client, project, paypal):
    v = approve_agreement(client, project)
    decision = authorize(client, project, v)
    submit(client, project, decision["operation"]["id"])
    audit = client.get(f"/api/projects/{project['id']}/audit/decisions/{decision['id']}", headers=project["auth"]["client"]).json()
    assert audit["paypal"]["api_target"].startswith("LOCAL TEST SERVER") and "not PayPal" in audit["paypal"]["api_target"]
