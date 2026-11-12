"""Hash-chain verification detects tampering (Phase 3).

Tampering is simulated the way an attacker with direct database access would
do it: drop the append-only triggers, then change rows.
"""

import json

import pytest

from app.agreements.versions.canonical import canonical_bytes, content_hash
from app.db import get_connection
from tests.conftest import rev

FULL = {
    "title": "T", "scope": "S", "deliverables": ["D"], "currency": "USD", "total_amount": "500",
    "milestones": [{"name": "A", "amount": "250"}, {"name": "B", "amount": "250"}],
}


@pytest.fixture
def three_versions(client, project):
    base = f"/api/projects/{project['id']}"
    d = client.post(f"{base}/draft", json=FULL).json()
    for n, total in enumerate(("500", "600", "700"), start=1):
        if n > 1:
            d = client.put(f"{base}/draft", json={**FULL, "total_amount": total, "milestones": [{"name": "A", "amount": total}]}, headers=rev(d)).json()
        assert client.post(f"{base}/versions", json={"confirm": True}, headers=rev(d)).status_code == 201
    return base


def verify(client, base):
    return client.get(f"{base}/versions/verify").json()


def tamper(test_settings, *statements):
    with get_connection(test_settings.resolved_database_path) as conn:
        conn.execute("DROP TRIGGER trg_versions_no_update")
        conn.execute("DROP TRIGGER trg_versions_no_delete")
        for sql, params in statements:
            conn.execute(sql, params)


def test_empty_chain(client, project):
    result = verify(client, f"/api/projects/{project['id']}")
    assert result["status"] == "empty" and result["versions_checked"] == 0


def test_valid_chain_verifies(client, three_versions):
    result = verify(client, three_versions)
    assert result["status"] == "verified"
    assert result["versions_checked"] == 3 and result["problems"] == []
    assert "not a blockchain" in result["explanation"]


def test_altered_snapshot_is_detected(client, three_versions, test_settings):
    with get_connection(test_settings.resolved_database_path) as conn:
        original = conn.execute("SELECT snapshot_json FROM agreement_versions WHERE version_no = 2").fetchone()[0]
    snapshot = json.loads(original)
    snapshot["terms"]["total_amount"] = "6000.00"
    forged = canonical_bytes(snapshot).decode()
    tamper(test_settings, ("UPDATE agreement_versions SET snapshot_json = ? WHERE version_no = 2", (forged,)))
    result = verify(client, three_versions)
    assert result["status"] == "invalid"
    assert {(p["version_no"], p["code"]) for p in result["problems"]} >= {(2, "HASH_MISMATCH")}


def test_rehashed_forgery_breaks_the_next_link(client, three_versions, test_settings):
    """Changing v2 and recomputing its hash still breaks v3's previous-hash link."""
    with get_connection(test_settings.resolved_database_path) as conn:
        snapshot = json.loads(conn.execute("SELECT snapshot_json FROM agreement_versions WHERE version_no = 2").fetchone()[0])
    snapshot["terms"]["total_amount"] = "6000.00"
    tamper(
        test_settings,
        (
            "UPDATE agreement_versions SET snapshot_json = ?, content_hash = ? WHERE version_no = 2",
            (canonical_bytes(snapshot).decode(), content_hash(snapshot)),
        ),
    )
    result = verify(client, three_versions)
    assert result["status"] == "invalid"
    assert (3, "PREVIOUS_HASH_MISMATCH") in {(p["version_no"], p["code"]) for p in result["problems"]}


def test_changed_previous_hash_is_detected(client, three_versions, test_settings):
    tamper(test_settings, ("UPDATE agreement_versions SET previous_hash = ? WHERE version_no = 3", ("c" * 64,)))
    result = verify(client, three_versions)
    assert (3, "PREVIOUS_HASH_MISMATCH") in {(p["version_no"], p["code"]) for p in result["problems"]}


def test_missing_version_is_detected(client, three_versions, test_settings):
    tamper(test_settings, ("DELETE FROM agreement_versions WHERE version_no = 2", ()))
    result = verify(client, three_versions)
    codes = {(p["version_no"], p["code"]) for p in result["problems"]}
    assert (3, "VERSION_MISSING") in codes and (3, "PREVIOUS_HASH_MISMATCH") in codes
