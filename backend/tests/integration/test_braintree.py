"""Braintree Sandbox payments behind the Authorization Gateway, against a fake Braintree client.

These are MOCKED tests: no request leaves the machine. The real Sandbox is exercised only by
scripts/braintree_sandbox_verify.py with the user's own Sandbox keys.
"""

from datetime import timedelta

import pytest
from pydantic import SecretStr

from app.braintree_client import config as bt_config
from app.config import Settings
from app.gateway import braintree_executor
from tests.conftest import approve_agreement
from tests.fake_braintree import FakeBraintree
from tests.integration.test_paypal_flow import authorize, submit, url


@pytest.fixture
def braintree(client):
    fake = FakeBraintree()
    client.app.state.braintree_client = fake
    yield fake
    client.app.state.braintree_client = None


def pay(client, project, op_id, role="client", **body):
    return client.post(url(project, f"/invoices/{op_id}/braintree/pay"), json={"confirm": True, **body}, headers=project["auth"][role])


def refresh(client, project, op_id):
    return client.post(url(project, f"/invoices/{op_id}/braintree/refresh"), headers=project["auth"]["freelancer"])


def detail(client, project, op_id):
    return client.get(url(project, f"/invoices/{op_id}"), headers=project["auth"]["freelancer"]).json()


def allowed(client, project, **kw):
    v = approve_agreement(client, project)
    decision = authorize(client, project, v, **kw)
    assert decision["decision"] == "ALLOW"
    return v, decision, decision["operation"]["id"]


def test_allow_then_client_confirmation_pays_exactly_once(client, project, braintree):
    _, decision, op_id = allowed(client, project)
    assert braintree.calls == []  # the ALLOW itself contacts nobody
    r = pay(client, project, op_id)
    assert r.status_code == 200, r.text
    op = r.json()
    assert op["state"] == "PAID" and op["payment_provider"] == "braintree"
    assert op["braintree_transaction_id"] == "bt000001" and op["braintree_status"] == "submitted_for_settlement"
    assert op["paid_at"] and op["paypal_invoice_id"] is None and op["reserves_funds"] is True
    sent = braintree.transactions["bt000001"]
    assert (sent["amount"], sent["currency"], sent["order_id"]) == ("250.00", "USD", op["invoice_number"])
    assert braintree.calls == ["merchant_accounts", "sale"]
    assert [e["event"] for e in op["events"]] == ["gateway_allow", "braintree_sale_started", "braintree_paid"]
    assert "bt000001" in op["events"][-1]["detail"] and "250.00 USD" in op["events"][-1]["detail"]


def test_duplicate_execution_is_refused(client, project, braintree):
    _, _, op_id = allowed(client, project)
    assert pay(client, project, op_id).json()["state"] == "PAID"
    again = pay(client, project, op_id)
    assert again.status_code == 409 and again.json()["error"]["code"] == "OPERATION_STATE_CONFLICT"
    assert braintree.calls.count("sale") == 1 and len(braintree.transactions) == 1


def test_blocked_requests_never_reach_braintree(client, project, braintree):
    v = approve_agreement(client, project)
    for amount in ("700.00", "250.01"):
        blocked = authorize(client, project, v, amount=amount)
        assert blocked["decision"] == "BLOCK" and blocked["operation"] is None
    # There is nothing to pay: no operation exists for a BLOCK, and a made-up id is not found.
    assert pay(client, project, "0" * 32).status_code == 404
    assert pay(client, project, blocked["id"]).status_code == 404  # a decision id is not an operation
    assert braintree.calls == []
    assert client.get("/api/braintree/status").json()["api_calls"] == 0


def test_only_the_client_can_pay_and_must_confirm(client, project, braintree):
    _, _, op_id = allowed(client, project)
    r = pay(client, project, op_id, role="freelancer")
    assert r.status_code == 403 and r.json()["error"]["code"] == "NOT_PAYER"
    h = project["auth"]["client"]
    assert client.post(url(project, f"/invoices/{op_id}/braintree/pay"), json={"confirm": False}, headers=h).status_code == 422
    assert client.post(url(project, f"/invoices/{op_id}/braintree/pay"), json={"confirm": True, "amount": "1.00"}, headers=h).status_code == 422
    assert client.post(url(project, f"/invoices/{op_id}/braintree/pay"), json={"confirm": True}, headers={"Authorization": ""}).status_code == 401
    assert braintree.calls == []


def test_declined_card_charges_nothing_and_can_be_retried(client, project, braintree):
    _, decision, op_id = allowed(client, project)
    op = pay(client, project, op_id, test_card="declined").json()
    assert op["state"] == "AUTHORIZED" and op["error_code"] == "BRAINTREE_DECLINED"
    assert op["braintree_transaction_id"] is None and "Do Not Honor" in op["error_message"]
    assert pay(client, project, op_id, test_card="visa").json()["state"] == "PAID"
    audit = client.get(f"/api/projects/{project['id']}/audit/decisions/{decision['id']}", headers=project["auth"]["client"]).json()
    attempts = audit["braintree"]["attempts"]
    assert [(a["kind"], a["success"], a["status"]) for a in attempts] == [
        ("sale", False, "processor_declined"), ("sale", True, "submitted_for_settlement")]
    assert audit["braintree"]["transaction_id"] == "bt000002" and audit["decision"]["decision"] == "ALLOW"


def test_invalid_credentials_leave_the_authorization_untouched(client, project, braintree):
    _, _, op_id = allowed(client, project)
    braintree.fail_next("merchant_accounts", "auth")
    r = pay(client, project, op_id)
    assert r.status_code == 502 and r.json()["error"]["code"] == "BRAINTREE_ERROR"
    assert "rejected the Sandbox credentials" in r.json()["error"]["message"]
    assert detail(client, project, op_id)["state"] == "AUTHORIZED" and braintree.calls.count("sale") == 0
    braintree.fail_next("sale", "auth")  # keys revoked between the two calls
    op = pay(client, project, op_id).json()
    assert op["state"] == "AUTHORIZED" and op["error_code"] == "BRAINTREE_AUTH"


def test_missing_credentials_are_reported_clearly(client, project):
    v = approve_agreement(client, project)
    op_id = authorize(client, project, v)["operation"]["id"]
    r = pay(client, project, op_id)
    assert r.status_code == 503 and r.json()["error"]["code"] == "BRAINTREE_NOT_CONFIGURED"
    assert client.get("/api/braintree/status").json()["configured"] is False
    assert detail(client, project, op_id)["state"] == "AUTHORIZED"


def test_timeout_after_charge_is_reconciled_not_repeated(client, project, braintree):
    _, _, op_id = allowed(client, project)
    braintree.fail_next("sale", "timeout_after")
    op = pay(client, project, op_id).json()
    assert op["state"] == "UNKNOWN" and op["error_code"] == "BRAINTREE_TIMEOUT" and op["reserves_funds"] is True
    op = pay(client, project, op_id).json()  # the retry searches first and adopts the existing charge
    assert op["state"] == "PAID" and op["braintree_transaction_id"] == "bt000001"
    assert braintree.calls.count("sale") == 1 and len(braintree.transactions) == 1


def test_timeout_before_charge_waits_before_allowing_a_retry(client, project, braintree, monkeypatch):
    _, _, op_id = allowed(client, project)
    braintree.fail_next("sale", "timeout_before")
    assert pay(client, project, op_id).json()["state"] == "UNKNOWN"
    early = pay(client, project, op_id)  # Braintree's search may not have caught up yet
    assert early.status_code == 409 and early.json()["error"]["code"] == "RECONCILE_TOO_EARLY"
    assert detail(client, project, op_id)["state"] == "UNKNOWN" and braintree.calls.count("sale") == 1
    monkeypatch.setattr(braintree_executor, "RECONCILE_NOT_FOUND_AFTER", timedelta(seconds=0))
    assert pay(client, project, op_id).json()["state"] == "PAID"
    assert len(braintree.transactions) == 1


def test_wrong_amount_from_braintree_is_never_marked_paid(client, project, braintree):
    _, _, op_id = allowed(client, project)
    braintree.override = {"amount": "700.00"}
    op = pay(client, project, op_id).json()
    assert op["state"] == "UNKNOWN" and op["error_code"] == "BRAINTREE_MISMATCH" and op["braintree_transaction_id"] is None


def test_currency_without_a_merchant_account_is_refused_before_charging(client, project):
    fake = FakeBraintree(currencies=("EUR",))
    client.app.state.braintree_client = fake
    try:
        v = approve_agreement(client, project)
        op_id = authorize(client, project, v)["operation"]["id"]
        r = pay(client, project, op_id)
        assert r.status_code == 422 and r.json()["error"]["code"] == "BRAINTREE_CURRENCY_UNSUPPORTED"
        assert fake.calls == ["merchant_accounts"] and detail(client, project, op_id)["state"] == "AUTHORIZED"
    finally:
        client.app.state.braintree_client = None


def test_status_lookup_updates_from_braintree_only(client, project, braintree):
    _, _, op_id = allowed(client, project)
    op = pay(client, project, op_id).json()
    braintree.transactions[op["braintree_transaction_id"]]["status"] = "settled"
    synced = refresh(client, project, op_id).json()
    assert synced["state"] == "PAID" and synced["braintree_status"] == "settled" and synced["last_synced_at"]
    braintree.fail_next("find", "network")
    failed = refresh(client, project, op_id)
    assert failed.status_code == 502 and detail(client, project, op_id)["braintree_status"] == "settled"
    braintree.transactions[op["braintree_transaction_id"]]["status"] = "voided"
    voided = refresh(client, project, op_id).json()
    assert voided["state"] == "FAILED" and voided["reserves_funds"] is False


def test_paypal_and_braintree_cannot_both_act_on_one_invoice(client, project, braintree, paypal):
    v = approve_agreement(client, project)
    first = authorize(client, project, v, i=0)["operation"]["id"]
    second = authorize(client, project, v, i=1)["operation"]["id"]
    assert pay(client, project, first).json()["state"] == "PAID"
    r = submit(client, project, first)
    assert r.status_code == 409 and paypal.calls == []
    assert client.post(url(project, f"/invoices/{first}/refresh"), headers=project["auth"]["client"]).status_code == 409
    assert submit(client, project, second).json()["state"] == "SENT"  # sent as a PayPal invoice
    r = pay(client, project, second)
    assert r.status_code == 409 and braintree.calls.count("sale") == 1
    assert refresh(client, project, second).json()["error"]["code"] == "PROVIDER_MISMATCH"


def test_connectivity_check_and_isolation(client, project, braintree):
    check = client.get(url(project, "/braintree/check"), headers=project["auth"]["client"]).json()
    assert check["authenticated"] is True and check["merchant_accounts"][0]["currency"] == "USD"
    braintree.fail_next("merchant_accounts", "auth")
    assert client.get(url(project, "/braintree/check"), headers=project["auth"]["client"]).json()["authenticated"] is False
    assert client.get(url(project, "/braintree/check"), headers={"Authorization": ""}).status_code == 401
    from tests.conftest import make_project

    _, _, op_id = allowed(client, project)
    other = make_project(client, title="Other")
    assert pay(client, other, op_id).status_code == 404


def test_export_and_timeline_carry_the_transaction_without_secrets(client, project, braintree):
    _, _, op_id = allowed(client, project)
    pay(client, project, op_id)
    h = project["auth"]["client"]
    export = client.get(f"/api/projects/{project['id']}/audit/export?format=json", headers=h)
    content = export.json()["content"]
    row = content["braintree_transactions"][0]
    assert (row["transaction_id"], row["amount"], row["currency"], row["status"]) == ("bt000001", "250.00", "USD", "submitted_for_settlement")
    assert content["invoice_operations"][0]["payment_provider"] == "braintree"
    assert "nonce" not in export.text and "private_key" not in export.text
    titles = [e["type"] for e in client.get(f"/api/projects/{project['id']}/audit/timeline", headers=h).json()["events"]]
    assert "invoice_braintree_paid" in titles


def test_configuration_is_sandbox_only_and_hides_keys():
    def settings(**kw):
        base = {"_env_file": None, "braintree_merchant_id": "m", "braintree_public_key": "pub", "braintree_private_key": SecretStr("priv-key-value")}
        return Settings(**{**base, **kw})

    assert bt_config.problem(settings()) is None
    assert "sandbox" in bt_config.problem(settings(braintree_environment="production"))
    assert "missing" in bt_config.problem(settings(braintree_private_key=SecretStr("")))
    cfg = bt_config.load(settings())
    assert "priv-key-value" not in repr(cfg) and "priv-key-value" not in repr(settings())
