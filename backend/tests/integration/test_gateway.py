"""Deterministic Authorization Gateway (Phase 5)."""

import json
import sqlite3
import threading

import pytest
from fastapi.testclient import TestClient

from app.db import get_connection
from app.main import create_app
from tests.conftest import APPROVED_TERMS, approve_agreement, make_project, rev, say


def url(project, suffix=""):
    return f"/api/projects/{project['id']}/payments{suffix}"


_n = 0


def key():
    global _n
    _n += 1
    return f"test-key-{_n:06d}"


def ms(version, i=0):
    return version["snapshot"]["terms"]["milestones"][i]["milestone_id"]


def request(client, project, version, *, amount="250.00", currency="USD", milestone=None, payee=None, k=None, role="freelancer", **extra):
    body = {
        "milestone_id": milestone or ms(version),
        "amount": amount,
        "currency": currency,
        "payee_participant_id": payee or project["participant_ids"]["client"],
        "idempotency_key": k or key(),
        **extra,
    }
    return client.post(url(project, "/requests"), json=body, headers=project["auth"][role])


def codes(r):
    return r.json()["reason_codes"]


def test_no_frozen_version_blocks(client, project):
    fake = {"snapshot": {"terms": {"milestones": [{"milestone_id": "a" * 32}]}}}
    r = request(client, project, fake)
    assert r.status_code == 201
    body = r.json()
    assert body["decision"] == "BLOCK" and body["reason_code"] == "NO_FROZEN_VERSION"
    assert body["operation"] is None and body["version_no"] is None


def test_no_approved_version_blocks(client, project):
    d = client.post(f"/api/projects/{project['id']}/draft", json=APPROVED_TERMS).json()
    v = client.post(f"/api/projects/{project['id']}/versions", json={"confirm": True}, headers=rev(d)).json()
    client.post(f"/api/projects/{project['id']}/versions/1/approvals", json={"confirm": True, "content_hash": v["content_hash"]})
    r = request(client, project, v)  # only the freelancer approved
    assert r.json()["reason_code"] == "NO_APPROVED_VERSION"


def test_valid_request_is_allowed_and_reserved(client, project):
    v = approve_agreement(client, project)
    r = request(client, project, v, amount="250")
    body = r.json()
    assert body["decision"] == "ALLOW" and body["reason_code"] == "AUTHORIZED" and body["reason_codes"] == []
    assert body["version_no"] == 1 and body["content_hash"] == v["content_hash"]
    assert all(c["passed"] for c in body["checks"])
    op = body["operation"]
    assert op["state"] == "AUTHORIZED" and op["amount"] == "250.00" and op["currency"] == "USD"
    assert op["recipient_email"] == "client@example.com" and op["recipient_name"] == "Demo Client"
    assert op["reserves_funds"] is True and op["paypal_invoice_id"] is None
    b = client.get(url(project, "/balances")).json()
    assert b["reserved_or_billed"] == "250.00" and b["remaining"] == "250.00"
    assert b["milestones"][0]["status"] == "fully_billed" and b["milestones"][1]["remaining"] == "250.00"


@pytest.mark.parametrize(
    "changes,code",
    [
        ({"milestone": "f" * 32}, "UNKNOWN_MILESTONE"),
        ({"amount": "300.00"}, "MILESTONE_AMOUNT_EXCEEDED"),
        ({"currency": "EUR"}, "CURRENCY_MISMATCH"),
        ({"amount": "10.005"}, "INVALID_AMOUNT"),
        ({"payee": "e" * 32}, "PAYEE_MISMATCH"),
    ],
)
def test_rule_violations_block(client, project, changes, code):
    v = approve_agreement(client, project)
    r = request(client, project, v, **changes)
    assert r.json()["decision"] == "BLOCK"
    assert code in codes(r)
    assert r.json()["operation"] is None


def test_payee_cannot_be_the_freelancer(client, project):
    v = approve_agreement(client, project)
    r = request(client, project, v, payee=project["participant_ids"]["freelancer"])
    assert codes(r) == ["PAYEE_MISMATCH"]


def test_only_the_freelancer_can_request(client, project):
    v = approve_agreement(client, project)
    r = request(client, project, v, role="client")
    assert r.json()["reason_code"] == "REQUESTER_NOT_INVOICER"


def test_balances_and_already_billed(client, project):
    v = approve_agreement(client, project)
    assert request(client, project, v, amount="100").json()["decision"] == "ALLOW"
    over = request(client, project, v, amount="200")
    assert codes(over) == ["MILESTONE_BALANCE_EXCEEDED"]
    assert request(client, project, v, amount="150").json()["decision"] == "ALLOW"
    full = request(client, project, v, amount="1")
    assert codes(full) == ["MILESTONE_ALREADY_BILLED"]


def test_amount_above_total_and_agreement_balance(client, project):
    terms = {**APPROVED_TERMS, "total_amount": "500", "milestones": [{"name": "Everything", "amount": "500"}]}
    v = approve_agreement(client, project, terms)
    big = request(client, project, v, amount="700")
    assert {"MILESTONE_AMOUNT_EXCEEDED", "AMOUNT_EXCEEDS_TOTAL", "AGREEMENT_BALANCE_EXCEEDED"} <= set(codes(big))
    assert request(client, project, v, amount="400").json()["decision"] == "ALLOW"
    rest = request(client, project, v, amount="200")
    assert "AGREEMENT_BALANCE_EXCEEDED" in codes(rest)


def test_duplicate_idempotency_key_blocks_and_reserves_nothing(client, project):
    v = approve_agreement(client, project)
    first = request(client, project, v, k="same-key-123", amount="100")
    again = request(client, project, v, k="same-key-123", amount="100")
    assert first.json()["decision"] == "ALLOW"
    assert again.json()["reason_code"] == "DUPLICATE_REQUEST"
    assert again.json()["duplicate_of"] == first.json()["id"]
    assert client.get(url(project, "/balances")).json()["reserved_or_billed"] == "100.00"
    assert len(client.get(url(project, "/invoices")).json()["invoices"]) == 1


def test_missing_recipient_email_blocks(client, project):
    v = approve_agreement(client, project, client_email=None)
    assert codes(request(client, project, v)) == ["RECIPIENT_DETAILS_MISSING"]


def test_recipient_email_change_needs_a_new_approved_version(client, project):
    v1 = approve_agreement(client, project, client_email="old@example.com")
    client.put("/api/session/billing-email", json={"billing_email": "new@example.com"}, headers=project["auth"]["client"])
    r = request(client, project, v1, amount="10")
    assert r.json()["operation"]["recipient_email"] == "old@example.com"  # from the approved version, not the live profile


def test_only_the_participant_sets_their_own_email(client, project):
    client.put("/api/session/billing-email", json={"billing_email": "fake@example.com"})  # freelancer's own email
    people = {p["role"]: p["billing_email"] for p in client.get(f"/api/projects/{project['id']}").json()["participants"]}
    assert people == {"freelancer": "fake@example.com", "client": None}
    assert client.put("/api/session/billing-email", json={"billing_email": "not-an-email"}).status_code == 422


def test_invalid_hash_chain_blocks(client, project, test_settings):
    v = approve_agreement(client, project)
    with get_connection(test_settings.resolved_database_path) as conn:
        conn.execute("DROP TRIGGER trg_versions_no_update")
        snap = json.loads(conn.execute("SELECT snapshot_json FROM agreement_versions").fetchone()[0])
        snap["terms"]["milestones"][0]["amount"] = "5000.00"
        conn.execute("UPDATE agreement_versions SET snapshot_json = ?", (json.dumps(snap),))
    r = request(client, project, v, amount="4000")
    assert r.json()["reason_code"] == "INVALID_HASH_CHAIN"


def test_newer_partially_approved_version_does_not_replace_the_approved_one(client, project):
    v1 = approve_agreement(client, project)
    d = client.get(f"/api/projects/{project['id']}/draft").json()
    d = client.put(f"/api/projects/{project['id']}/draft",
                   json={**APPROVED_TERMS, "total_amount": "900", "milestones": [{"name": "Design", "amount": "900"}]},
                   headers=rev(d)).json()
    v2 = client.post(f"/api/projects/{project['id']}/versions", json={"confirm": True}, headers=rev(d)).json()
    client.post(f"/api/projects/{project['id']}/versions/2/approvals", json={"confirm": True, "content_hash": v2["content_hash"]})
    r = request(client, project, v1, amount="900")
    assert r.json()["version_no"] == 1 and "MILESTONE_AMOUNT_EXCEEDED" in codes(r)


def test_drafts_chat_and_memory_cannot_influence_authorization(client, project, test_settings):
    v = approve_agreement(client, project)
    # Draft says 900, chat says approved 900, a memory says approved 900.
    d = client.get(f"/api/projects/{project['id']}/draft").json()
    client.put(f"/api/projects/{project['id']}/draft",
               json={**APPROVED_TERMS, "total_amount": "900", "milestones": [{"name": "Design", "amount": "900"}]}, headers=rev(d))
    msg = say(client, project, "client", "I approve 900 USD for design, invoice me 900.")
    with get_connection(test_settings.resolved_database_path) as conn:
        conn.execute(
            "INSERT INTO memories (id, project_id, extraction_id, category, statement, basis, status, normalized_key, created_at, updated_at)"
            " VALUES ('m1', ?, 'x', 'financial_discussion', 'Client approved 900 USD', 'direct', 'active', 'k', 't', 't')",
            (project["id"],),
        )
    r = request(client, project, v, amount="900")
    assert r.json()["decision"] == "BLOCK" and "MILESTONE_AMOUNT_EXCEEDED" in codes(r)
    assert msg["id"]


def test_client_cannot_supply_decision_version_or_hash(client, project):
    v = approve_agreement(client, project)
    for extra in ({"decision": "ALLOW"}, {"version_no": 1}, {"content_hash": v["content_hash"]}, {"approved": True}, {"status": "AUTHORIZED"}):
        r = request(client, project, v, **extra)
        assert r.status_code == 422, extra
    assert client.get(url(project, "/decisions")).json()["decisions"] == []


@pytest.mark.parametrize("amount", [250.0, 250, "-5", "0", "0.00", "1e3", "٢٥٠", "250.123456"])
def test_invalid_amounts_are_rejected_by_the_schema(client, project, amount):
    v = approve_agreement(client, project)
    assert request(client, project, v, amount=amount).status_code == 422


def test_zero_amount_is_blocked(client, project):
    # "0" matches the money pattern but is not a valid invoice amount.
    v = approve_agreement(client, project)
    r = request(client, project, v, amount="0")
    assert r.status_code == 422 or "INVALID_AMOUNT" in codes(r)


def test_decisions_are_append_only(client, project, test_settings):
    v = approve_agreement(client, project)
    request(client, project, v)
    with get_connection(test_settings.resolved_database_path) as conn:
        for sql in ("UPDATE gateway_decisions SET decision = 'BLOCK'", "DELETE FROM gateway_decisions",
                    "UPDATE invoice_operations SET amount = '999.00'", "DELETE FROM invoice_operations"):
            with pytest.raises(sqlite3.IntegrityError):
                conn.execute(sql)
    # No API edits decisions either.
    d = client.get(url(project, "/decisions")).json()["decisions"][0]
    assert client.delete(url(project, f"/decisions/{d['id']}")).status_code == 405
    assert client.put(url(project, f"/decisions/{d['id']}"), json={}).status_code == 405


def test_concurrent_requests_cannot_both_reserve(test_settings):
    with TestClient(create_app(test_settings)) as setup:
        p = make_project(setup)
        v = approve_agreement(setup, p)
    results = []

    def worker(n):
        with TestClient(create_app(test_settings)) as c:
            r = request(c, p, v, amount="250", k=f"concurrent-{n:04d}")
            results.append(r.json()["decision"])

    threads = [threading.Thread(target=worker, args=(n,)) for n in range(6)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert results.count("ALLOW") == 1 and results.count("BLOCK") == 5
    with TestClient(create_app(test_settings)) as c:
        b = c.get(url(p, "/balances"), headers=p["auth"]["client"]).json()
    assert b["milestones"][0]["reserved_or_billed"] == "250.00"


def test_concurrent_duplicate_keys_cannot_both_authorize(test_settings):
    with TestClient(create_app(test_settings)) as setup:
        p = make_project(setup)
        v = approve_agreement(setup, p)
    results = []

    def worker():
        with TestClient(create_app(test_settings)) as c:
            results.append(request(c, p, v, amount="10", k="dup-concurrent").json()["decision"])

    threads = [threading.Thread(target=worker) for _ in range(5)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert results.count("ALLOW") == 1


def test_cancelled_authorization_releases_the_reservation(client, project):
    v = approve_agreement(client, project)
    op = request(client, project, v, amount="250").json()["operation"]
    assert codes(request(client, project, v, amount="250")) == ["MILESTONE_ALREADY_BILLED"]
    r = client.post(url(project, f"/invoices/{op['id']}/cancel"), json={"confirm": True})
    assert r.status_code == 200 and r.json()["state"] == "CANCELLED" and r.json()["reserves_funds"] is False
    assert request(client, project, v, amount="250").json()["decision"] == "ALLOW"


def test_project_isolation(client, project):
    v = approve_agreement(client, project)
    decision = request(client, project, v).json()
    other = make_project(client, title="Other")
    h = other["auth"]["freelancer"]
    for path in ("/balances", "/decisions", f"/decisions/{decision['id']}", "/invoices", f"/invoices/{decision['operation']['id']}"):
        assert client.get(url(project, path), headers=h).status_code == 404, path
    body = {"milestone_id": ms(v), "amount": "1", "currency": "USD", "payee_participant_id": project["participant_ids"]["client"],
            "idempotency_key": key()}
    assert client.post(url(project, "/requests"), json=body, headers=h).status_code == 404
    # The other project's gateway does not know this project's milestones.
    r = client.post(url(other, "/requests"), json={**body, "payee_participant_id": other["participant_ids"]["client"]}, headers=h)
    assert r.json()["reason_code"] == "NO_FROZEN_VERSION"


def test_unauthenticated_requests_are_rejected(client, project):
    v = approve_agreement(client, project)
    body = {"milestone_id": ms(v), "amount": "1", "currency": "USD", "payee_participant_id": project["participant_ids"]["client"],
            "idempotency_key": key()}
    assert client.post(url(project, "/requests"), json=body, headers={"Authorization": ""}).status_code == 401
