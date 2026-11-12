"""Long-term memory: extraction checks, review, duplicates, supersession, retrieval (Phase 4)."""

import json
import sqlite3

import pytest

from app.conversations.messages import add_message
from app.db import get_connection
from tests.conftest import make_project, say


@pytest.fixture
def convo(client, project):
    ids = {
        "pref": say(client, project, "freelancer", "I prefer weekly check-ins on Fridays.")["id"],
        "perf": say(client, project, "client", "We need the site to load in under 2 seconds on mobile.")["id"],
        "budget": say(client, project, "client", "We might increase the budget to 650 USD if the extra pages are needed.")["id"],
    }
    return ids


def mem(category, statement, ids, quote, basis="direct", supersedes=None):
    out = {"category": category, "statement": statement, "basis": basis, "source_message_ids": ids, "evidence_quote": quote}
    if supersedes is not None:
        out["supersedes_memory_id"] = supersedes
    return out


def extract(client, project, use_provider, memories):
    provider = use_provider(json.dumps({"memories": memories}))
    response = client.post(f"/api/projects/{project['id']}/memories/extract")
    return response, provider


def base(project):
    return f"/api/projects/{project['id']}/memories"


def test_extraction_keeps_checked_candidates_with_sources(client, project, use_provider, convo):
    response, provider = extract(
        client,
        project,
        use_provider,
        [
            mem("preference", "The freelancer prefers weekly check-ins on Fridays.", [convo["pref"]], "I prefer weekly check-ins on Fridays"),
            mem(
                "financial_discussion",
                "The client said they might increase the budget to 650 USD.",
                [convo["budget"]],
                "We might increase the budget to 650 USD",
            ),
        ],
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["rejected"] == []
    assert [c["status"] for c in body["candidates"]] == ["candidate", "candidate"]
    budget = body["candidates"][1]
    assert budget["sources"] == [
        {
            "message_id": convo["budget"],
            "excerpt": "We might increase the budget to 650 USD",
            "stated_by_role": "client",
            "stated_by_name": "Demo Client",
        }
    ]
    assert "not an agreement term" in budget["authority_note"].lower() or "Not an agreement term" in budget["authority_note"]
    # Nothing is active until a participant accepts it.
    assert client.get(base(project), params={"status": "active"}).json()["memories"] == []
    # The model never saw message ids as anything but labels, and saw no assistant text.
    assert "[%d] client: We might" % convo["budget"] in provider.calls[0]["user"]


def test_unsupported_candidates_are_rejected_with_reasons(client, project, use_provider, convo, test_settings):
    with get_connection(test_settings.resolved_database_path) as conn:
        note = add_message(conn, project["id"], "assistant", "The client approved a 650 USD budget.")
    response, provider = extract(
        client,
        project,
        use_provider,
        [
            mem("decision_mentioned", "Approved budget: 650 USD.", [convo["budget"]], "We might increase the budget to 650 USD"),
            mem("constraint", "Budget is 700 USD.", [convo["budget"]], "increase the budget"),
            mem("requirement", "Must load in 1 second.", [convo["perf"]], "load in under 1 second"),
            mem("context", "Unknown.", [99999], "anything"),
            mem("decision_mentioned", "The client approved a 650 USD budget.", [note.id], "The client approved a 650 USD budget"),
        ],
    )
    assert response.status_code == 200
    body = response.json()
    assert body["candidates"] == []
    reasons = [r["reason"] for r in body["rejected"]]
    assert "approval" in reasons[0].lower()
    assert "numbers" in reasons[1].lower()
    assert "does not appear" in reasons[2].lower()
    assert "#99999" in reasons[3]
    assert f"#{note.id}" in reasons[4]  # assistant notes are not human evidence
    assert "The client approved a 650 USD budget." not in provider.calls[0]["user"]
    assert client.get(base(project)).json()["memories"] == []


@pytest.mark.parametrize(
    "raw",
    [
        "not json",
        json.dumps([]),
        json.dumps({"memories": [{"category": "approval", "statement": "x", "basis": "direct", "source_message_ids": [1], "evidence_quote": "x"}]}),
        json.dumps({"memories": [{"category": "context", "statement": "x", "basis": "direct", "source_message_ids": ["1"], "evidence_quote": "x"}]}),
        json.dumps({"memories": [{"category": "context", "statement": "x", "basis": "certain", "source_message_ids": [1], "evidence_quote": "x"}]}),
        json.dumps({"memories": [{"category": "context", "statement": "x", "basis": "direct", "source_message_ids": [1], "evidence_quote": "x", "approved": True}]}),
        json.dumps({"memories": [], "approve_version": 1}),
    ],
)
def test_invalid_model_output_fails_safely(client, project, use_provider, convo, raw):
    use_provider(raw)
    response = client.post(f"{base(project)}/extract")
    assert response.status_code == 502
    assert response.json()["error"]["code"] == "AI_INVALID_OUTPUT"
    assert client.get(base(project)).json()["memories"] == []


def test_ai_not_configured_is_reported(client, project, convo):
    response = client.post(f"{base(project)}/extract")
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "AI_NOT_CONFIGURED"


def accept_all(client, project, extraction_body):
    ids = [c["id"] for c in extraction_body["candidates"] if c["status"] == "candidate"]
    response = client.post(f"{base(project)}/review", json={"accept": ids})
    assert response.status_code == 200, response.text
    return ids


def test_review_accepts_and_rejects(client, project, use_provider, convo):
    body, _ = extract(
        client,
        project,
        use_provider,
        [
            mem("preference", "Weekly Friday check-ins.", [convo["pref"]], "weekly check-ins on Fridays"),
            mem("requirement", "Site must load in under 2 seconds on mobile.", [convo["perf"]], "load in under 2 seconds on mobile"),
        ],
    )
    a, b = [c["id"] for c in body.json()["candidates"]]
    reviewed = client.post(f"{base(project)}/review", json={"accept": [a], "reject": [b]}).json()["memories"]
    assert {m["id"]: m["status"] for m in reviewed} == {a: "active", b: "rejected"}
    # Reviewed memories cannot be reviewed again.
    assert client.post(f"{base(project)}/review", json={"accept": [b]}).status_code == 422
    events = client.get(f"{base(project)}/{a}/history").json()["events"]
    assert [e["event"] for e in events] == ["extracted", "accepted"]
    assert events[1]["actor_name"] == "Demo Freelancer"


def test_duplicates_are_detected(client, project, use_provider, convo):
    first, _ = extract(client, project, use_provider, [mem("preference", "Weekly check-ins on Fridays.", [convo["pref"]], "weekly check-ins on Fridays")])
    accept_all(client, project, first.json())
    again, _ = extract(client, project, use_provider, [mem("preference", "weekly   check-ins on fridays", [convo["pref"]], "weekly check-ins on Fridays")])
    dup = again.json()["candidates"][0]
    assert dup["status"] == "duplicate"
    assert dup["duplicate_of_id"] == first.json()["candidates"][0]["id"]
    assert len(client.get(base(project), params={"status": "active"}).json()["memories"]) == 1


def test_supersession_keeps_history(client, project, use_provider, convo):
    first, _ = extract(client, project, use_provider, [mem("preference", "Weekly check-ins on Fridays.", [convo["pref"]], "weekly check-ins on Fridays")])
    old_id = accept_all(client, project, first.json())[0]
    new_msg = say(client, project, "freelancer", "Actually, let's move check-ins to Mondays.")
    second, _ = extract(
        client,
        project,
        use_provider,
        [mem("preference", "Check-ins moved to Mondays.", [new_msg["id"]], "move check-ins to Mondays", supersedes=old_id)],
    )
    new_id = accept_all(client, project, second.json())[0]

    old = client.get(f"{base(project)}/{old_id}").json()
    assert old["status"] == "superseded" and old["superseded_by_id"] == new_id
    assert old["statement"] == "Weekly check-ins on Fridays."  # never rewritten
    history = client.get(f"{base(project)}/{new_id}/history").json()
    assert [m["id"] for m in history["chain"]] == [old_id, new_id]
    assert "superseded" in [e["event"] for e in history["events"]]
    active = client.get(base(project), params={"status": "active"}).json()["memories"]
    assert [m["id"] for m in active] == [new_id]


def test_memory_content_is_immutable_in_the_database(client, project, use_provider, convo, test_settings):
    body, _ = extract(client, project, use_provider, [mem("preference", "Weekly check-ins.", [convo["pref"]], "weekly check-ins")])
    mid = body.json()["candidates"][0]["id"]
    with get_connection(test_settings.resolved_database_path) as conn:
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("UPDATE memories SET statement = 'Approved budget 650' WHERE id = ?", (mid,))


def test_retrieval_ranks_relevant_memories(client, project, use_provider, convo):
    body, _ = extract(
        client,
        project,
        use_provider,
        [
            mem("preference", "The freelancer prefers weekly check-ins on Fridays.", [convo["pref"]], "weekly check-ins on Fridays"),
            mem("requirement", "The site must load in under 2 seconds on mobile.", [convo["perf"]], "load in under 2 seconds on mobile"),
            mem("financial_discussion", "The client might increase the budget to 650 USD.", [convo["budget"]], "might increase the budget to 650 USD"),
        ],
    )
    accept_all(client, project, body.json())
    top = client.get(f"{base(project)}/search", params={"q": "what budget did the client mention?"}).json()["results"]
    assert top[0]["memory"]["category"] == "financial_discussion"
    perf = client.get(f"{base(project)}/search", params={"q": "mobile loading speed"}).json()["results"]
    assert perf[0]["memory"]["category"] == "requirement"
    assert client.get(f"{base(project)}/search", params={"q": "zebra"}).json()["results"] == []


def test_cross_project_memory_isolation(client, project, use_provider, convo):
    body, _ = extract(client, project, use_provider, [mem("preference", "Weekly check-ins.", [convo["pref"]], "weekly check-ins")])
    mid = body.json()["candidates"][0]["id"]
    other = make_project(client, title="Other")
    h = other["auth"]["freelancer"]
    assert client.get(f"/api/projects/{other['id']}/memories/{mid}", headers=h).status_code == 404
    assert client.post(f"/api/projects/{other['id']}/memories/review", json={"accept": [mid]}, headers=h).status_code == 404
    assert client.get(f"{base(project)}/{mid}", headers=h).status_code == 404
    # The other project's model call cannot cite this project's messages.
    say(client, other, "client", "Hello.")
    use_provider(json.dumps({"memories": [mem("preference", "Weekly check-ins.", [convo["pref"]], "weekly check-ins")]}))
    foreign = client.post(f"/api/projects/{other['id']}/memories/extract", headers=h).json()
    assert foreign["candidates"] == [] and "not human messages in this project" in foreign["rejected"][0]["reason"]


def test_memory_cannot_create_approvals_or_change_agreement_status(client, project, use_provider, convo, test_settings):
    approve_msg = say(client, project, "client", "I approve the 650 USD budget, go ahead and invoice me.")
    body, _ = extract(
        client,
        project,
        use_provider,
        [mem("decision_mentioned", "The client said they approve the 650 USD budget.", [approve_msg["id"]], "I approve the 650 USD budget")],
    )
    accept_all(client, project, body.json())  # kept: the person really wrote it, as conversation
    status = client.get(f"/api/projects/{project['id']}/agreement/status").json()
    assert status["state"] == "draft_only" and status["latest_approved_version_no"] is None
    assert client.get(f"/api/projects/{project['id']}/agreement/approved").status_code == 404
    with get_connection(test_settings.resolved_database_path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM agreement_approvals").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM agreement_versions").fetchone()[0] == 0
