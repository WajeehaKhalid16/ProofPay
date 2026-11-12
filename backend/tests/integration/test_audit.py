"""Verification and audit views and exports (Phase 7)."""

import csv
import hashlib
import io
import json

from app.db import get_connection
from tests.conftest import APPROVED_TERMS, approve_agreement, make_project, rev

_n = 0


def request(client, project, version, amount="250.00", i=0):
    global _n
    _n += 1
    body = {"milestone_id": version["snapshot"]["terms"]["milestones"][i]["milestone_id"], "amount": amount, "currency": "USD",
            "payee_participant_id": project["participant_ids"]["client"], "idempotency_key": f"audit-key-{_n:06d}"}
    return client.post(f"/api/projects/{project['id']}/payments/requests", json=body).json()


def audit(project, suffix):
    return f"/api/projects/{project['id']}/audit{suffix}"


def scenario(client, project, paypal):
    v1 = approve_agreement(client, project)
    allow = request(client, project, v1)
    client.post(f"/api/projects/{project['id']}/payments/invoices/{allow['operation']['id']}/submit", json={"confirm": True})
    block = request(client, project, v1, amount="9999")
    return v1, allow, block


def test_timeline_contains_only_recorded_events_in_order(client, project, paypal):
    v1, allow, block = scenario(client, project, paypal)
    t = client.get(audit(project, "/timeline"), params={"limit": 200}).json()
    events = t["events"]
    assert [e["at"] for e in events] == sorted(e["at"] for e in events)
    types = [e["type"] for e in events]
    for expected in ("project_created", "access_key_issued", "draft_created", "version_frozen", "version_approved",
                     "gateway_allow", "gateway_block", "invoice_create_started", "invoice_created", "invoice_sent"):
        assert expected in types, expected
    assert types.count("version_approved") == 2
    frozen = next(e for e in events if e["type"] == "version_frozen")
    assert frozen["authoritative"] and frozen["refs"]["version_no"] == 1 and frozen["actor_role"] == "freelancer"
    allow_event = next(e for e in events if e["refs"]["decision_id"] == allow["id"] and e["source"] == "gateway")
    assert allow_event["refs"]["operation_id"] == allow["operation"]["id"]
    assert t["verification"]["status"] == "verified"
    assert any("not stored" in lim or "not kept" in lim for lim in t["limitations"])
    # Nothing in the timeline invents a draft revision history.
    assert types.count("draft_saved") <= 1


def test_timeline_pagination_is_stable(client, project, paypal):
    scenario(client, project, paypal)
    full = client.get(audit(project, "/timeline"), params={"limit": 200}).json()["events"]
    pages, offset = [], 0
    while offset is not None:
        page = client.get(audit(project, "/timeline"), params={"offset": offset, "limit": 3}).json()
        pages += page["events"]
        offset = page["next_offset"]
    assert [e["id"] for e in pages] == [e["id"] for e in full]
    assert client.get(audit(project, "/timeline"), params={"limit": 500}).status_code == 422


def test_decision_audit_links_decision_version_condition_and_invoice(client, project, paypal):
    v1, allow, block = scenario(client, project, paypal)
    a = client.get(audit(project, f"/decisions/{allow['id']}")).json()
    assert a["decision"]["decision"] == "ALLOW"
    assert a["version"]["version_no"] == 1 and a["version"]["content_hash"] == v1["content_hash"]
    assert a["version"]["is_latest_fully_approved"] and [x["role"] for x in a["version"]["approvals"]] == ["freelancer", "client"]
    assert a["condition"]["milestone_amount"] == "250.00" and a["condition"]["total_amount"] == "500.00"
    assert a["reservation"]["active"] is True and a["reservation"]["amount"] == "250.00"
    assert a["paypal"]["invoice_id"] == "INV2-TEST-0001" and a["paypal"]["status_source"] == "paypal"
    assert [e["event"] for e in a["operation_events"]][-1] == "sent"

    b = client.get(audit(project, f"/decisions/{block['id']}")).json()
    assert b["decision"]["decision"] == "BLOCK" and b["reservation"] is None and b["paypal"] is None
    assert b["condition"]["milestone_amount"] == "250.00"  # the condition the request broke
    failed = [c for c in b["decision"]["checks"] if not c["passed"]]
    assert {c["rule"] for c in failed} >= {"milestone_amount", "agreement_total"}


def test_decisions_can_be_listed_per_version(client, project, paypal):
    v1, allow, block = scenario(client, project, paypal)
    d = client.get(f"/api/projects/{project['id']}/draft").json()
    terms = {**APPROVED_TERMS, "total_amount": "800", "milestones": [{"name": "Design", "amount": "400"}, {"name": "Build", "amount": "400"}]}
    client.put(f"/api/projects/{project['id']}/draft", json=terms, headers=rev(d))
    v2 = approve_agreement(client, project, terms)
    request(client, project, v2, amount="100", i=1)
    by_v1 = client.get(f"/api/projects/{project['id']}/payments/decisions", params={"version_no": 1}).json()["decisions"]
    by_v2 = client.get(f"/api/projects/{project['id']}/payments/decisions", params={"version_no": 2}).json()["decisions"]
    assert {d["id"] for d in by_v1} == {allow["id"], block["id"]}
    assert len(by_v2) == 1 and by_v2[0]["version_no"] == 2


def test_json_export_has_manifest_checksum_and_no_secrets(client, project, paypal, test_settings):
    scenario(client, project, paypal)
    r = client.get(audit(project, "/export"), params={"format": "json"})
    assert r.status_code == 200
    assert r.headers["content-disposition"].startswith("attachment; filename=\"proofpay-audit-")
    doc = r.json()
    m, content = doc["manifest"], doc["content"]
    assert m["project_id"] == project["id"] and m["generated_at"] and m["format"] == "proofpay.audit-export.v1"
    recomputed = hashlib.sha256(json.dumps(content, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()
    assert recomputed == m["content_sha256"] == r.headers["x-content-sha256"]
    assert "not a legal certificate" in m["notice"]
    assert m["record_counts"]["agreement_versions"] == 1 and m["record_counts"]["gateway_decisions"] == 2
    assert content["hash_chain_verification"]["status"] == "verified"
    assert content["invoice_operations"][0]["events"]
    # Never any keys, tokens, their hashes or PayPal credentials.
    text = r.text
    with get_connection(test_settings.resolved_database_path) as conn:
        hashes = [row[0] for row in conn.execute("SELECT access_key_hash FROM participants")]
        hashes += [row[0] for row in conn.execute("SELECT token_hash FROM sessions")]
    for secret in [*project["access_keys"].values(), *project["tokens"].values(), *hashes, "test-secret", "A21-token"]:
        assert secret not in text, secret
    # The event type "access_key_issued" may appear (it records that a key was issued); key material never does.
    for marker in ("ppk_", "pps_", "access_key_hash", "token_hash", "client_secret"):
        assert marker not in text, marker


def test_csv_exports_and_formula_injection_is_neutralized(client, project, paypal):
    v1 = approve_agreement(client, project)
    global _n
    _n += 1
    body = {"milestone_id": v1["snapshot"]["terms"]["milestones"][0]["milestone_id"], "amount": "10", "currency": "USD",
            "payee_participant_id": project["participant_ids"]["client"], "idempotency_key": f"audit-key-{_n:06d}",
            "description": "=HYPERLINK(\"http://evil.example\")"}
    client.post(f"/api/projects/{project['id']}/payments/requests", json=body)
    for table in ("decisions", "invoices", "versions", "timeline"):
        r = client.get(audit(project, "/export"), params={"format": "csv", "table": table})
        assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
        rows = list(csv.reader(io.StringIO(r.content.decode("utf-8-sig"))))
        assert len(rows) >= 2, table
        for row in rows[1:]:
            for cell in row:
                assert not cell.startswith(("=", "+", "@")), (table, cell)
    invoices = client.get(audit(project, "/export"), params={"format": "csv", "table": "invoices"}).content.decode("utf-8-sig")
    assert "'=HYPERLINK" in invoices or "=HYPERLINK" not in invoices


def test_audit_is_project_isolated_and_authenticated(client, project, paypal):
    v1, allow, block = scenario(client, project, paypal)
    other = make_project(client, title="Other")
    h = other["auth"]["client"]
    for path in ("/timeline", f"/decisions/{allow['id']}", "/export"):
        assert client.get(audit(project, path), headers=h).status_code == 404
        assert client.get(audit(project, path), headers={"Authorization": ""}).status_code == 401
    # The other project's own audit does not see this decision.
    assert client.get(audit(other, f"/decisions/{allow['id']}"), headers=h).status_code == 404
    assert all(e["refs"]["decision_id"] != allow["id"] for e in client.get(audit(other, "/timeline"), headers=h).json()["events"])


def test_audit_reports_invalid_chain_from_the_backend(client, project, paypal, test_settings):
    scenario(client, project, paypal)
    with get_connection(test_settings.resolved_database_path) as conn:
        conn.execute("DROP TRIGGER trg_versions_no_update")
        conn.execute("UPDATE agreement_versions SET previous_hash = ?", ("1" * 64,))
    t = client.get(audit(project, "/timeline")).json()
    assert t["verification"]["status"] == "invalid"
    export = client.get(audit(project, "/export")).json()
    assert export["content"]["hash_chain_verification"]["status"] == "invalid"
