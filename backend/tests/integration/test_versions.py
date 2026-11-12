"""Frozen agreement versions and bilateral approvals (Phase 3)."""

import sqlite3
import threading

import pytest
from fastapi.testclient import TestClient

from app.db import get_connection
from app.main import create_app
from tests.conftest import make_project, rev

FULL = {
    "title": "Website redesign",
    "scope": "Five responsive pages",
    "deliverables": ["Five pages"],
    "currency": "USD",
    "total_amount": "500",
    "revision_allowance": 2,
    "additional_terms": "Hosting not included",
    "milestones": [{"name": "Design", "amount": "250"}, {"name": "Build", "amount": "250"}],
}


def url(project, suffix=""):
    return f"/api/projects/{project['id']}{suffix}"


@pytest.fixture
def draft(client, project):
    return client.post(url(project, "/draft"), json=FULL).json()


def freeze(client, project, draft, headers=None):
    return client.post(url(project, "/versions"), json={"confirm": True}, headers={**rev(draft), **(headers or {})})


def approve(client, project, version, role):
    return client.post(
        url(project, f"/versions/{version['version_no']}/approvals"),
        json={"confirm": True, "content_hash": version["content_hash"]},
        headers=project["auth"][role],
    )


def save(client, project, **changes):
    current = client.get(url(project, "/draft")).json()
    body = {**FULL, **changes}
    return client.put(url(project, "/draft"), json=body, headers=rev(current)).json()


def test_freeze_valid_draft_creates_version_1(client, project, draft):
    response = freeze(client, project, draft)
    assert response.status_code == 201, response.text
    v = response.json()
    assert v["version_no"] == 1
    assert v["previous_hash"] == "0" * 64
    assert len(v["content_hash"]) == 64
    assert v["status"] == "awaiting_approvals"
    assert v["approvals"] == []
    terms = v["snapshot"]["terms"]
    assert terms["total_amount"] == "500.00" and [m["amount"] for m in terms["milestones"]] == ["250.00", "250.00"]
    assert v["snapshot"]["frozen_from_draft_revision"] == draft["revision"]
    assert v["frozen_by_name"] == "Demo Freelancer"
    # Freezing does not change the draft.
    assert client.get(url(project, "/draft")).json() == draft


def test_freeze_requires_confirmation_and_revision(client, project, draft):
    assert client.post(url(project, "/versions"), json={"confirm": False}, headers=rev(draft)).status_code == 422
    assert client.post(url(project, "/versions"), json={}, headers=rev(draft)).status_code == 422
    assert client.post(url(project, "/versions"), json={"confirm": True}).status_code == 428
    assert client.get(url(project, "/versions")).json()["versions"] == []


def test_freeze_invalid_draft_is_rejected(client, project):
    incomplete = client.post(url(project, "/draft"), json={**FULL, "total_amount": "600"}).json()
    response = freeze(client, project, incomplete)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "DRAFT_INCOMPLETE"
    assert any("MILESTONE_SUM_MISMATCH" in f["message"] for f in response.json()["error"]["fields"])
    assert client.get(url(project, "/versions")).json()["versions"] == []


def test_freeze_stale_revision_is_rejected(client, project, draft):
    save(client, project, scope="Changed after the freezer loaded the draft")
    response = freeze(client, project, draft)  # still revision 1
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "REVISION_CONFLICT"
    assert client.get(url(project, "/versions")).json()["versions"] == []


def test_freezing_unchanged_terms_twice_is_rejected(client, project, draft):
    assert freeze(client, project, draft).status_code == 201
    response = freeze(client, project, draft)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VERSION_UNCHANGED"
    assert len(client.get(url(project, "/versions")).json()["versions"]) == 1


def test_duplicate_version_numbers_are_impossible_in_the_database(client, project, draft, test_settings):
    v1 = freeze(client, project, draft).json()
    with get_connection(test_settings.resolved_database_path) as conn:
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO agreement_versions (id, project_id, version_no, snapshot_json, content_hash, previous_hash,"
                " draft_revision, frozen_by, created_at) VALUES ('x', ?, 1, '{}', ?, ?, 1, ?, 't')",
                (project["id"], "a" * 64, v1["content_hash"], project["participant_ids"]["freelancer"]),
            )


def test_concurrent_freezes_create_exactly_one_version(test_settings):
    with TestClient(create_app(test_settings)) as setup:
        p = make_project(setup)
        d = setup.post(f"/api/projects/{p['id']}/draft", json=FULL, headers=p["auth"]["freelancer"]).json()

    results: list[int] = []

    def worker(role):
        with TestClient(create_app(test_settings)) as c:
            r = c.post(f"/api/projects/{p['id']}/versions", json={"confirm": True}, headers={**rev(d), **p["auth"][role]})
            results.append(r.status_code)

    threads = [threading.Thread(target=worker, args=(role,)) for role in ("freelancer", "client", "freelancer", "client")]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert sorted(results).count(201) == 1
    assert all(code in (201, 422) for code in results)  # losers see VERSION_UNCHANGED
    with TestClient(create_app(test_settings)) as check:
        versions = check.get(f"/api/projects/{p['id']}/versions", headers=p["auth"]["client"]).json()["versions"]
    assert [v["version_no"] for v in versions] == [1]


def test_frozen_versions_cannot_be_edited_or_deleted(client, project, draft, test_settings):
    freeze(client, project, draft)
    with get_connection(test_settings.resolved_database_path) as conn:
        for sql in (
            "UPDATE agreement_versions SET snapshot_json = '{}'",
            "UPDATE agreement_versions SET content_hash = ?",
            "DELETE FROM agreement_versions",
        ):
            with pytest.raises(sqlite3.IntegrityError):
                conn.execute(sql, ("b" * 64,)) if "?" in sql else conn.execute(sql)
    # There is no API to edit a version.
    assert client.put(url(project, "/versions/1"), json={}).status_code == 405
    assert client.patch(url(project, "/versions/1"), json={}).status_code == 405
    assert client.delete(url(project, "/versions/1")).status_code == 405


def test_draft_edits_do_not_modify_frozen_versions(client, project, draft):
    v1 = freeze(client, project, draft).json()
    save(client, project, scope="Seven pages", total_amount="650", milestones=[{"name": "Design", "amount": "300"}, {"name": "Build", "amount": "350"}])
    after = client.get(url(project, "/versions/1")).json()
    assert after["snapshot"] == v1["snapshot"]
    assert after["content_hash"] == v1["content_hash"]
    status = client.get(url(project, "/agreement/status")).json()
    assert status["draft_differs_from_latest_version"] is True


def test_bilateral_approval_flow(client, project, draft):
    v1 = freeze(client, project, draft).json()

    r = approve(client, project, v1, "freelancer")
    assert r.status_code == 201
    assert r.json()["status"] == "partially_approved"
    assert r.json()["approved_roles"] == ["freelancer"]
    assert client.get(url(project, "/agreement/approved")).status_code == 404

    r = approve(client, project, v1, "client")
    assert r.status_code == 201
    body = r.json()
    assert body["status"] == "fully_approved"
    assert [(a["role"], a["participant_name"]) for a in body["approvals"]] == [
        ("freelancer", "Demo Freelancer"),
        ("client", "Demo Client"),
    ]
    assert all(a["content_hash"] == v1["content_hash"] and a["created_at"] for a in body["approvals"])

    approved = client.get(url(project, "/agreement/approved")).json()
    assert approved["version_no"] == 1
    status = client.get(url(project, "/agreement/status")).json()
    assert status["state"] == "fully_approved" and status["latest_approved_version_no"] == 1


def test_same_identity_cannot_approve_twice_or_for_the_other_role(client, project, draft):
    v1 = freeze(client, project, draft).json()
    assert approve(client, project, v1, "freelancer").status_code == 201
    second = approve(client, project, v1, "freelancer")
    assert second.status_code == 409
    assert second.json()["error"]["code"] == "ALREADY_APPROVED"
    # There is no way to name a role: an extra field is rejected and the role comes from the session.
    forged = client.post(
        url(project, "/versions/1/approvals"),
        json={"confirm": True, "content_hash": v1["content_hash"], "role": "client"},
        headers=project["auth"]["freelancer"],
    )
    assert forged.status_code == 422
    v = client.get(url(project, "/versions/1")).json()
    assert v["status"] == "partially_approved" and len(v["approvals"]) == 1


def test_unauthorized_approvals_are_rejected(client, project, draft):
    v1 = freeze(client, project, draft).json()
    body = {"confirm": True, "content_hash": v1["content_hash"]}
    path = url(project, "/versions/1/approvals")
    assert client.post(path, json=body, headers={"Authorization": ""}).status_code == 401
    outsider = make_project(client, title="Other")
    assert client.post(path, json=body, headers=outsider["auth"]["client"]).status_code == 404
    assert client.post(path, json={**body, "confirm": False}, headers=project["auth"]["client"]).status_code == 422
    assert client.get(path).json()["approvals"] == []


def test_approval_is_tied_to_the_exact_hash(client, project, draft):
    v1 = freeze(client, project, draft).json()
    wrong = client.post(
        url(project, "/versions/1/approvals"), json={"confirm": True, "content_hash": "f" * 64}, headers=project["auth"]["client"]
    )
    assert wrong.status_code == 409
    assert wrong.json()["error"]["code"] == "HASH_MISMATCH"
    assert client.get(url(project, "/versions/1/approvals")).json()["approvals"] == []
    assert approve(client, project, v1, "client").status_code == 201


def test_approvals_do_not_carry_over_and_new_versions_need_fresh_approvals(client, project, draft):
    v1 = freeze(client, project, draft).json()
    approve(client, project, v1, "freelancer")
    approve(client, project, v1, "client")

    edited = save(client, project, scope="Seven pages", total_amount="650", milestones=[{"name": "Design", "amount": "300"}, {"name": "Build", "amount": "350"}])
    v2 = freeze(client, project, edited).json()
    assert v2["version_no"] == 2
    assert v2["previous_hash"] == v1["content_hash"]
    assert v2["approvals"] == [] and v2["status"] == "awaiting_approvals"

    # Version 1 stays the authoritative agreement until version 2 is fully approved.
    assert client.get(url(project, "/agreement/approved")).json()["version_no"] == 1
    status = client.get(url(project, "/agreement/status")).json()
    assert status["state"] == "awaiting_approvals" and status["latest_approved_version_no"] == 1

    # The old version can no longer be approved by anyone new, and v1 approvals are untouched.
    approve(client, project, v2, "client")
    assert client.get(url(project, "/agreement/approved")).json()["version_no"] == 1
    approve(client, project, v2, "freelancer")
    assert client.get(url(project, "/agreement/approved")).json()["version_no"] == 2
    statuses = {v["version_no"]: v["status"] for v in client.get(url(project, "/versions")).json()["versions"]}
    assert statuses == {1: "superseded", 2: "fully_approved"}
    assert len(client.get(url(project, "/versions/1/approvals")).json()["approvals"]) == 2


def test_only_latest_version_can_be_approved(client, project, draft):
    v1 = freeze(client, project, draft).json()
    edited = save(client, project, scope="Changed")
    freeze(client, project, edited)
    late = approve(client, project, v1, "client")
    assert late.status_code == 409
    assert late.json()["error"]["code"] == "VERSION_SUPERSEDED"
    detail = client.get(url(project, "/versions/1"), headers=project["auth"]["client"]).json()
    assert detail["status"] == "superseded" and detail["can_approve"] is False


def test_can_approve_reflects_the_signed_in_participant(client, project, draft):
    v1 = freeze(client, project, draft).json()
    approve(client, project, v1, "freelancer")
    as_freelancer = client.get(url(project, "/versions/1"), headers=project["auth"]["freelancer"]).json()
    as_client = client.get(url(project, "/versions/1"), headers=project["auth"]["client"]).json()
    assert as_freelancer["can_approve"] is False and "already approved" in as_freelancer["approve_blocked_reason"]
    assert as_client["can_approve"] is True


def test_approval_records_are_append_only(client, project, draft, test_settings):
    v1 = freeze(client, project, draft).json()
    approve(client, project, v1, "freelancer")
    with get_connection(test_settings.resolved_database_path) as conn:
        for sql in ("UPDATE agreement_approvals SET role = 'client'", "DELETE FROM agreement_approvals"):
            with pytest.raises(sqlite3.IntegrityError):
                conn.execute(sql)
        # A forged approval row for the wrong role/participant is rejected by the database.
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO agreement_approvals (id, version_id, project_id, participant_id, role, content_hash, created_at)"
                " SELECT 'forged', id, project_id, ?, 'client', content_hash, 't' FROM agreement_versions",
                (project["participant_ids"]["freelancer"],),
            )


def test_new_draft_from_version_leaves_version_untouched(client, project, draft):
    v1 = freeze(client, project, draft).json()
    changed = save(client, project, scope="Changed", total_amount="700", milestones=[{"name": "One", "amount": "700"}])
    restored = client.post(url(project, "/draft/from-version/1"), headers=rev(changed))
    assert restored.status_code == 200
    d = restored.json()
    assert d["scope"] == FULL["scope"] and d["total_amount"] == "500.00"
    assert [m["name"] for m in d["milestones"]] == ["Design", "Build"]
    assert d["revision"] == changed["revision"] + 1
    assert client.get(url(project, "/versions/1")).json()["content_hash"] == v1["content_hash"]
    assert client.post(url(project, "/draft/from-version/1"), headers=rev(changed)).status_code == 409  # stale


def test_status_without_versions_is_draft_only(client, project, draft):
    status = client.get(url(project, "/agreement/status")).json()
    assert status["state"] == "draft_only" and status["latest_approved_version_no"] is None
    missing = client.get(url(project, "/agreement/approved"))
    assert missing.status_code == 404 and missing.json()["error"]["code"] == "NO_APPROVED_AGREEMENT"
