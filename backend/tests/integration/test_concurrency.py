"""Optimistic concurrency for agreement drafts (If-Match revisions)."""

import pytest

from tests.conftest import rev

FULL = {
    "title": "T",
    "scope": "S",
    "deliverables": ["D"],
    "currency": "USD",
    "total_amount": "500",
    "milestones": [{"name": "A", "amount": "250"}, {"name": "B", "amount": "250"}],
}


@pytest.fixture
def draft(client, project):
    response = client.post(f"/api/projects/{project['id']}/draft", json=FULL)
    assert response.status_code == 201
    return response.json()


def url(project, suffix=""):
    return f"/api/projects/{project['id']}/draft{suffix}"


def body_from(draft, **changes):
    return {
        **FULL,
        "milestones": [{"id": m["id"], "name": m["name"], "amount": m["amount"]} for m in draft["milestones"]],
        **changes,
    }


def test_stale_full_draft_save_returns_409_and_keeps_newer_data(client, project, draft):
    first = client.put(url(project), json=body_from(draft, scope="Client added 2 pages"), headers=rev(draft))
    assert first.status_code == 200 and first.json()["revision"] == 2

    stale = client.put(url(project), json=body_from(draft, scope="Stale editor scope"), headers=rev(draft))
    assert stale.status_code == 409
    assert stale.json()["error"]["code"] == "REVISION_CONFLICT"
    current = client.get(url(project)).json()
    assert current["scope"] == "Client added 2 pages"
    assert current["revision"] == 2


def test_stale_milestone_writes_return_409(client, project, draft):
    client.put(url(project), json=body_from(draft, scope="newer"), headers=rev(draft))  # revision -> 2
    mid = draft["milestones"][0]["id"]
    stale = rev(draft)
    attempts = [
        client.post(url(project, "/milestones"), json={"name": "C", "amount": "1"}, headers=stale),
        client.patch(url(project, f"/milestones/{mid}"), json={"amount": "1"}, headers=stale),
        client.delete(url(project, f"/milestones/{mid}"), headers=stale),
        client.put(url(project, "/milestones/order"), json={"milestone_ids": [m["id"] for m in reversed(draft["milestones"])]}, headers=stale),
        client.post(url(project, "/apply-milestone-sum"), json={"confirm": True}, headers=stale),
    ]
    assert [r.status_code for r in attempts] == [409] * 5
    current = client.get(url(project)).json()
    assert current["revision"] == 2
    assert [m["amount"] for m in current["milestones"]] == ["250.00", "250.00"]


def test_every_write_requires_if_match(client, project, draft):
    mid = draft["milestones"][0]["id"]
    attempts = [
        client.put(url(project), json=FULL),
        client.post(url(project, "/milestones"), json={"name": "C"}),
        client.patch(url(project, f"/milestones/{mid}"), json={"name": "x"}),
        client.delete(url(project, f"/milestones/{mid}")),
        client.put(url(project, "/milestones/order"), json={"milestone_ids": []}),
        client.post(url(project, "/apply-milestone-sum"), json={"confirm": True}),
        client.post(url(project, "/review-ai-fields")),
    ]
    assert [r.status_code for r in attempts] == [428] * 7
    assert all(r.json()["error"]["code"] == "REVISION_REQUIRED" for r in attempts)
    assert client.get(url(project)).json()["revision"] == 1


@pytest.mark.parametrize("header", ["abc", "-1", "1.5", '"x"'])
def test_malformed_if_match_is_rejected(client, project, draft, header):
    response = client.put(url(project), json=FULL, headers={"If-Match": header})
    assert response.status_code == 422


def test_revision_increments_exactly_once_per_successful_write(client, project, draft):
    current = draft
    mid = draft["milestones"][0]["id"]
    writes = [
        lambda d: client.put(url(project), json=body_from(d, scope="x"), headers=rev(d)),
        lambda d: client.post(url(project, "/milestones"), json={"name": "C", "amount": "1"}, headers=rev(d)),
        lambda d: client.patch(url(project, f"/milestones/{mid}"), json={"amount": "249"}, headers=rev(d)),
        lambda d: client.put(url(project, "/milestones/order"), json={"milestone_ids": [m["id"] for m in reversed(d["milestones"])]}, headers=rev(d)),
        lambda d: client.post(url(project, "/apply-milestone-sum"), json={"confirm": True}, headers=rev(d)),
        lambda d: client.delete(url(project, f"/milestones/{mid}"), headers=rev(d)),
    ]
    for write in writes:
        before = current["revision"]
        response = write(current)
        assert response.status_code in (200, 201), response.text
        current = response.json()
        assert current["revision"] == before + 1
        assert client.get(url(project)).json()["revision"] == before + 1


def test_failed_writes_do_not_increment_revision(client, project, draft):
    mid = draft["milestones"][0]["id"]
    h = rev(draft)
    failures = [
        client.put(url(project), json={**FULL, "total_amount": "-1"}, headers=h),
        client.put(url(project), json={**FULL, "milestones": [{"id": "nope", "name": "x"}]}, headers=h),
        client.patch(url(project, f"/milestones/{mid}"), json={"amount": "1.234"}, headers=h),
        client.patch(url(project, "/milestones/unknown"), json={"amount": "1"}, headers=h),
        client.post(url(project, "/milestones"), json={"name": "​"}, headers=h),
        client.put(url(project, "/milestones/order"), json={"milestone_ids": [mid]}, headers=h),
        client.post(url(project, "/apply-milestone-sum"), json={"confirm": False}, headers=h),
        client.post(url(project, "/review-ai-fields"), headers=h),  # nothing AI-proposed
    ]
    assert all(r.status_code in (404, 422) for r in failures), [r.status_code for r in failures]
    after = client.get(url(project)).json()
    assert after["revision"] == 1
    assert after == {**draft}


def test_currency_cannot_change_between_validation_and_write(client, project, draft, test_settings, monkeypatch):
    """F-07: validation and write happen under one write lock.

    A concurrent writer that tries to switch the currency while a milestone
    amount is being validated is blocked (database locked) instead of
    interleaving, so a USD-precision amount can never land under JPY.
    """
    import sqlite3

    from app.agreements import drafts as drafts_mod

    original = drafts_mod._load_milestone
    seen: list[str] = []

    def racing(conn, project_id, milestone_id):
        row = original(conn, project_id, milestone_id)
        other = sqlite3.connect(test_settings.resolved_database_path, timeout=0.2)
        try:
            other.execute("UPDATE agreement_drafts SET currency = 'JPY' WHERE project_id = ?", (project_id,))
            other.commit()
            seen.append("interleaved")
        except sqlite3.OperationalError as exc:
            seen.append(str(exc))
        finally:
            other.close()
        return row

    monkeypatch.setattr(drafts_mod, "_load_milestone", racing)
    mid = draft["milestones"][0]["id"]
    response = client.patch(url(project, f"/milestones/{mid}"), json={"amount": "50.50"}, headers=rev(draft))
    assert response.status_code == 200
    assert seen == ["database is locked"]
    after = client.get(url(project)).json()
    assert after["currency"] == "USD"
    assert after["milestones"][0]["amount"] == "50.50"


def test_stale_write_against_missing_draft_is_404(client, project):
    response = client.put(url(project), json=FULL, headers={"If-Match": '"1"'})
    assert response.status_code == 404
