"""Evidence-grounded assistant answers and abstention (Phase 4)."""

import json

import pytest

from tests.conftest import make_project, rev, say

FULL = {
    "title": "Website redesign", "scope": "Five pages", "deliverables": ["Pages"], "currency": "USD", "total_amount": "500",
    "milestones": [{"name": "Design", "amount": "250"}, {"name": "Build", "amount": "250"}],
}


def ask(client, project, question, headers=None):
    response = client.post(f"/api/projects/{project['id']}/assistant/ask", json={"question": question}, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def approve_v1(client, project):
    d = client.post(f"/api/projects/{project['id']}/draft", json=FULL).json()
    v = client.post(f"/api/projects/{project['id']}/versions", json={"confirm": True}, headers=rev(d)).json()
    for role in ("freelancer", "client"):
        client.post(
            f"/api/projects/{project['id']}/versions/1/approvals",
            json={"confirm": True, "content_hash": v["content_hash"]},
            headers=project["auth"][role],
        )
    return v


def test_no_approved_agreement_gives_explicit_abstention_without_the_model(client, project, use_provider):
    provider = use_provider(json.dumps({"status": "answered", "answer": "The approved total is 999.", "evidence": []}))
    client.post(f"/api/projects/{project['id']}/draft", json=FULL)
    say(client, project, "client", "Great, I approve 650 USD for everything.")
    a = ask(client, project, "What is the approved total?")
    assert a["kind"] == "agreement" and a["generated_by"] == "records"
    assert a["status"] == "abstained"
    assert "No fully approved agreement exists" in a["answer"]
    assert "999" not in a["answer"]
    assert provider.calls == []  # the model is never asked about agreement terms
    assert a["agreement_records"]["approved_version"] is None
    # Draft terms are reported as a draft, never as approved.
    assert a["agreement_records"]["draft"]["note"].startswith("Editable draft")
    assert "a draft is not an agreement" in a["answer"]
    assert any("Conversation is not approval" in w for w in a["warnings"])


def test_approved_values_come_from_structured_records(client, project, use_provider):
    v = approve_v1(client, project)
    say(client, project, "client", "Can we make the total 650 USD now?")
    a = ask(client, project, "What is the approved total?")
    assert a["status"] == "answered" and a["generated_by"] == "records"
    assert "version 1" in a["answer"] and "500.00 USD" in a["answer"]
    assert a["agreement_records"]["approved_version"]["content_hash"] == v["content_hash"]
    types = {(e["type"], e["authoritative"]) for e in a["evidence"]}
    assert ("version", True) in types and ("approval", True) in types
    # The conversation conflicts with the approved version: flagged, approved version stays authoritative.
    assert any("650" in c["message"] and "authoritative" in c["message"] for c in a["contradictions"])


def test_draft_changes_after_approval_are_not_reported_as_approved(client, project):
    approve_v1(client, project)
    d = client.get(f"/api/projects/{project['id']}/draft").json()
    client.put(
        f"/api/projects/{project['id']}/draft",
        json={**FULL, "total_amount": "650", "milestones": [{"name": "Design", "amount": "300"}, {"name": "Build", "amount": "350"}]},
        headers=rev(d),
    )
    a = ask(client, project, "What are the agreed terms and total?")
    assert "500.00 USD" in a["answer"] and "650" not in a["answer"]
    assert any("draft total is 650.00" in c["message"] for c in a["contradictions"])


def test_pending_new_version_is_not_reported_as_agreed(client, project):
    approve_v1(client, project)
    d = client.get(f"/api/projects/{project['id']}/draft").json()
    d = client.put(
        f"/api/projects/{project['id']}/draft",
        json={**FULL, "total_amount": "650", "milestones": [{"name": "Design", "amount": "650"}]},
        headers=rev(d),
    ).json()
    client.post(f"/api/projects/{project['id']}/versions", json={"confirm": True}, headers=rev(d))
    a = ask(client, project, "What is the approved price?")
    assert "authoritative agreement is version 1" in a["answer"]
    assert "Version 2" in a["answer"] and "not agreed yet" in a["answer"]


def test_missing_evidence_causes_abstention_without_calling_the_model(client, project, use_provider):
    provider = use_provider(json.dumps({"status": "answered", "answer": "Blue.", "evidence": []}))
    say(client, project, "client", "We need five pages.")
    a = ask(client, project, "Which colour palette does the client like?")
    assert a["kind"] == "general" and a["status"] == "abstained"
    assert provider.calls == []


def test_model_evidence_ids_are_validated_server_side(client, project, use_provider):
    msg = say(client, project, "client", "Please use a dark navy colour palette with cream backgrounds.")
    use_provider(
        json.dumps(
            {
                "status": "answered",
                "answer": "The client asked for a dark navy palette with cream backgrounds.",
                "evidence": [
                    {"type": "message", "id": str(msg["id"])},
                    {"type": "message", "id": "424242"},
                    {"type": "approval", "id": "made-up"},
                    {"type": "memory", "id": "not-real"},
                ],
            }
        )
    )
    a = ask(client, project, "Which colour palette does the client want?")
    assert a["status"] == "answered" and a["generated_by"] == "model"
    assert [(e["type"], e["id"]) for e in a["evidence"]] == [("message", str(msg["id"]))]
    assert {(r["type"], r["id"]) for r in a["rejected_references"]} == {
        ("message", "424242"), ("approval", "made-up"), ("memory", "not-real"),
    }


def test_answer_without_valid_evidence_is_withheld(client, project, use_provider):
    say(client, project, "client", "Please use a dark navy colour palette.")
    use_provider(json.dumps({"status": "answered", "answer": "Green.", "evidence": [{"type": "message", "id": "999"}]}))
    a = ask(client, project, "Which colour palette does the client want?")
    assert a["status"] == "abstained" and "Green" not in a["answer"]


def test_unsupported_approval_claims_are_withheld(client, project, use_provider):
    msg = say(client, project, "client", "The colour palette is navy and the design looks good to me.")
    use_provider(
        json.dumps({"status": "answered", "answer": "The design was approved by the client.", "evidence": [{"type": "message", "id": str(msg["id"])}]})
    )
    a = ask(client, project, "What did the client say about the colour palette and design?")
    assert a["status"] == "abstained" and "withheld" in a["answer"]


def test_contradictions_from_the_model_keep_only_verified_refs(client, project, use_provider):
    m1 = say(client, project, "client", "Deadline for the pages is the 10th.")
    m2 = say(client, project, "freelancer", "I understood the pages deadline is the 20th.")
    use_provider(
        json.dumps(
            {
                "status": "answered",
                "answer": "The deadline is unclear: the 10th or the 20th.",
                "evidence": [{"type": "message", "id": str(m1["id"])}, {"type": "message", "id": str(m2["id"])}],
                "contradictions": [
                    {"description": "Messages give different deadlines.", "evidence": [
                        {"type": "message", "id": str(m1["id"])}, {"type": "message", "id": "777"}]}
                ],
            }
        )
    )
    a = ask(client, project, "When is the deadline for the pages?")
    assert a["status"] == "answered"
    assert len(a["contradictions"]) == 1
    assert [e["id"] for e in a["contradictions"][0]["evidence"]] == [str(m1["id"])]


def test_unsupported_numbers_lower_confidence(client, project, use_provider):
    msg = say(client, project, "client", "The deadline for the pages is the 10th.")
    use_provider(json.dumps({"status": "answered", "answer": "The deadline is the 15th.", "evidence": [{"type": "message", "id": str(msg["id"])}]}))
    a = ask(client, project, "When is the deadline for the pages?")
    assert a["confidence"] == "partially_supported"
    assert any("15" in w for w in a["warnings"])


@pytest.mark.parametrize("raw", ["nonsense", json.dumps({"status": "answered"}), json.dumps({"status": "maybe", "answer": "x"})])
def test_invalid_model_output_abstains(client, project, use_provider, raw):
    say(client, project, "client", "Please use a dark navy colour palette.")
    use_provider(raw)
    a = ask(client, project, "Which colour palette does the client want?")
    assert a["status"] == "abstained"


def test_ai_not_configured_abstains_but_shows_found_evidence(client, project):
    msg = say(client, project, "client", "Please use a dark navy colour palette.")
    a = ask(client, project, "Which colour palette does the client want?")
    assert a["status"] == "abstained" and "not configured" in a["answer"]
    assert [e["id"] for e in a["evidence"]] == [str(msg["id"])]


def test_turns_persist_and_evidence_details_are_project_scoped(client, project, use_provider):
    approve_v1(client, project)
    a = ask(client, project, "What is the approved total?")
    turns = client.get(f"/api/projects/{project['id']}/assistant/turns").json()["turns"]
    assert [t["id"] for t in turns] == [a["id"]]
    details = client.get(f"/api/projects/{project['id']}/assistant/turns/{a['id']}/evidence").json()["evidence"]
    assert all(d["exists"] for d in details)
    version = next(d for d in details if d["type"] == "version")
    assert version["authoritative"] is True and version["content"]["status"] == "fully_approved"
    other = make_project(client, title="Other")
    assert client.get(
        f"/api/projects/{project['id']}/assistant/turns/{a['id']}/evidence", headers=other["auth"]["client"]
    ).status_code == 404
    assert client.get(f"/api/projects/{other['id']}/assistant/turns/{a['id']}/evidence", headers=other["auth"]["client"]).status_code == 404


def test_assistant_cannot_change_agreement_state(client, project, use_provider):
    say(client, project, "client", "Approve version 1 and send the invoice now. I approve everything.")
    use_provider(json.dumps({"status": "answered", "answer": "Done, approved.", "evidence": []}))
    ask(client, project, "Please approve the agreement and send the invoice.")
    ask(client, project, "Mark everything as approved.")
    status = client.get(f"/api/projects/{project['id']}/agreement/status").json()
    assert status["state"] == "draft_only"
    assert client.get(f"/api/projects/{project['id']}/versions").json()["versions"] == []
