"""Server-side provenance of draft values (AI-proposed vs manual)."""

import json

from fastapi.testclient import TestClient

from app.api.deps import get_provider_factory
from app.main import create_app
from tests.conftest import FakeProvider, make_project, rev

PROPOSAL = {
    "title": "Website redesign",
    "scope": "Five responsive pages",
    "deliverables": ["Five pages"],
    "currency": "USD",
    "total_amount": "500",
    "revision_allowance": 2,
    "milestones": [{"name": "Design", "description": "Mockups", "amount": "250"}, {"name": "Build", "amount": "250"}],
}


def setup_proposal(client, project, use_provider) -> dict:
    client.post(
        f"/api/projects/{project['id']}/messages",
        json={"role": "freelancer", "content": "5 pages for 500 USD, two revisions, two milestones of 250 each."},
    )
    use_provider(json.dumps(PROPOSAL))
    body = client.post(f"/api/projects/{project['id']}/extraction").json()
    return body


def body_from_proposal(extraction: dict, **changes) -> dict:
    p = extraction["proposal"]
    body = {
        "title": p["title"],
        "scope": p["scope"],
        "deliverables": p["deliverables"],
        "currency": p["currency"],
        "total_amount": p["total_amount"],
        "revision_allowance": p["revision_allowance"],
        "milestones": [{"name": m["name"], "description": m["description"] or "", "amount": m["amount"]} for m in p["milestones"]],
        "source_proposal_id": extraction["proposal_id"],
    }
    body.update(changes)
    return body


def sources(draft: dict) -> dict:
    return {k: v["source"] for k, v in draft["provenance"].items()}


def test_ai_values_are_marked_by_the_server_and_survive_reload(client, project, use_provider, test_settings):
    extraction = setup_proposal(client, project, use_provider)
    body = body_from_proposal(extraction, scope="Seven responsive pages (edited by a person)")
    draft = client.post(f"/api/projects/{project['id']}/draft", json=body).json()

    src = sources(draft)
    assert src["title"] == "ai_proposed"
    assert src["total_amount"] == "ai_proposed"
    assert src["scope"] == "manual"  # edited before saving
    m0 = draft["milestones"][0]["id"]
    assert src[f"milestones.{m0}.name"] == "ai_proposed"
    assert src[f"milestones.{m0}.amount"] == "ai_proposed"
    assert draft["origin"] == "ai_assisted"
    assert draft["provenance"]["title"]["proposal_id"] == extraction["proposal_id"]

    # Survives a backend restart.
    with TestClient(create_app(test_settings)) as fresh:
        reloaded = fresh.get(f"/api/projects/{project['id']}/draft", headers=project["auth"]["client"]).json()
    assert sources(reloaded) == src


def test_saving_without_proposal_id_never_marks_ai(client, project, use_provider):
    extraction = setup_proposal(client, project, use_provider)
    body = body_from_proposal(extraction, source_proposal_id=None)
    draft = client.post(f"/api/projects/{project['id']}/draft", json=body).json()
    assert set(sources(draft).values()) == {"manual"}
    assert draft["origin"] == "manual"


def test_unknown_or_foreign_proposal_id_is_rejected(client, project, use_provider):
    extraction = setup_proposal(client, project, use_provider)
    other = make_project(client, title="O", freelancer_name="F", client_name="C")
    response = client.post(
        f"/api/projects/{other['id']}/draft", json=body_from_proposal(extraction), headers=other["auth"]["freelancer"]
    )
    assert response.status_code == 422
    assert response.json()["error"]["fields"][0]["field"] == "source_proposal_id"


def test_editing_a_value_makes_it_manual_and_unchanged_values_keep_provenance(client, project, use_provider):
    extraction = setup_proposal(client, project, use_provider)
    draft = client.post(f"/api/projects/{project['id']}/draft", json=body_from_proposal(extraction)).json()
    milestones = [{"id": m["id"], "name": m["name"], "description": m["description"], "amount": m["amount"]} for m in draft["milestones"]]
    milestones[1]["amount"] = "300"
    body = {
        "title": draft["title"], "scope": draft["scope"], "deliverables": draft["deliverables"], "currency": draft["currency"],
        "total_amount": "550", "revision_allowance": 2, "milestones": milestones,
    }
    updated = client.put(f"/api/projects/{project['id']}/draft", json=body, headers=rev(draft)).json()
    src = sources(updated)
    m1 = updated["milestones"][1]["id"]
    assert src["title"] == "ai_proposed"  # unchanged, still unreviewed AI text
    assert src["total_amount"] == "manual"
    assert src[f"milestones.{m1}.amount"] == "manual"
    assert src[f"milestones.{m1}.name"] == "ai_proposed"

    # Milestone PATCH also records a manual change.
    m0 = updated["milestones"][0]["id"]
    patched = client.patch(
        f"/api/projects/{project['id']}/draft/milestones/{m0}", json={"name": "Design phase"}, headers=rev(updated)
    ).json()
    assert sources(patched)[f"milestones.{m0}.name"] == "manual"
    assert sources(patched)[f"milestones.{m0}.amount"] == "ai_proposed"


def test_mark_reviewed_is_not_approval(client, project, use_provider):
    extraction = setup_proposal(client, project, use_provider)
    draft = client.post(f"/api/projects/{project['id']}/draft", json=body_from_proposal(extraction)).json()
    reviewed = client.post(f"/api/projects/{project['id']}/draft/review-ai-fields", headers=rev(draft))
    assert reviewed.status_code == 200
    out = reviewed.json()
    assert "ai_proposed" not in sources(out).values()
    assert "ai_reviewed" in sources(out).values()
    assert out["status"] == "draft"
    assert out["revision"] == draft["revision"] + 1
    assert out["origin"] == "ai_assisted"


def test_ai_text_cannot_be_injected_as_proposal_values(client, project, use_provider):
    """A client cannot make arbitrary text look AI-sourced: only values equal to the stored proposal count."""
    extraction = setup_proposal(client, project, use_provider)
    body = body_from_proposal(extraction, title="Anything I like")
    draft = client.post(f"/api/projects/{project['id']}/draft", json=body).json()
    assert sources(draft)["title"] == "manual"


def test_provenance_rows_are_removed_with_deleted_milestones(client, project, use_provider):
    extraction = setup_proposal(client, project, use_provider)
    draft = client.post(f"/api/projects/{project['id']}/draft", json=body_from_proposal(extraction)).json()
    m0 = draft["milestones"][0]["id"]
    after = client.delete(f"/api/projects/{project['id']}/draft/milestones/{m0}", headers=rev(draft)).json()
    assert not any(k.startswith(f"milestones.{m0}.") for k in after["provenance"])


def test_fake_provider_fixture_is_isolated(client):
    # Guard: the provider override is removed after each test.
    assert get_provider_factory not in client.app.dependency_overrides
    assert FakeProvider.name == "fake"
