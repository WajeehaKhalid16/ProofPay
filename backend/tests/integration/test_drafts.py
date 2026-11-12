import pytest

from tests.conftest import make_project, rev

FULL = {
    "title": "Website redesign",
    "scope": "Five responsive pages",
    "deliverables": ["Five pages", "Responsive layout"],
    "currency": "usd",
    "total_amount": "500",
    "revision_allowance": 2,
    "additional_terms": "Hosting not included",
    "milestones": [
        {"name": "Design", "description": "Mockups", "amount": "250"},
        {"name": "Build", "description": "Implementation", "amount": "250.00"},
    ],
}


def draft_url(project):
    return f"/api/projects/{project['id']}/draft"


def create(client, project, body=FULL):
    response = client.post(draft_url(project), json=body)
    assert response.status_code == 201, response.text
    return response.json()


def test_create_empty_draft_reports_everything_missing(client, project):
    response = client.post(draft_url(project))
    assert response.status_code == 201
    draft = response.json()
    assert draft["status"] == "draft"
    assert draft["revision"] == 1
    assert draft["validation"]["is_complete"] is False
    codes = {i["code"] for i in draft["validation"]["issues"]}
    assert {"TITLE_MISSING", "SCOPE_MISSING", "DELIVERABLES_MISSING", "CURRENCY_MISSING", "TOTAL_MISSING", "MILESTONES_MISSING"} <= codes


def test_get_draft_before_creation_is_404(client, project):
    response = client.get(draft_url(project))
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "DRAFT_NOT_FOUND"


def test_second_create_conflicts(client, project):
    create(client, project)
    assert client.post(draft_url(project)).status_code == 409


def test_full_draft_is_complete_and_normalized(client, project):
    draft = create(client, project)
    assert draft["status"] == "draft"
    assert draft["revision"] == 1
    assert draft["currency"] == "USD"
    assert draft["total_amount"] == "500.00"
    assert [m["amount"] for m in draft["milestones"]] == ["250.00", "250.00"]
    assert all(m["currency"] == "USD" for m in draft["milestones"])
    assert [m["position"] for m in draft["milestones"]] == [0, 1]
    assert draft["milestone_sum"] == "500.00"
    assert draft["validation"] == {"is_complete": True, "issues": []}


def test_edit_draft_keeps_milestone_ids_and_removes_omitted(client, project):
    draft = create(client, project)
    design, build = draft["milestones"]
    body = {
        **FULL,
        "scope": "Seven responsive pages",
        "deliverables": ["Seven pages"],
        "total_amount": "650",
        "milestones": [
            {"id": build["id"], "name": "Build", "amount": "400"},
            {"name": "Extra pages", "amount": "250"},
        ],
    }
    response = client.put(draft_url(project), json=body, headers=rev(draft))
    assert response.status_code == 200
    updated = response.json()
    assert updated["scope"] == "Seven responsive pages"
    assert updated["milestones"][0]["id"] == build["id"]
    assert design["id"] not in {m["id"] for m in updated["milestones"]}
    assert updated["milestone_sum"] == "650.00"
    assert updated["validation"]["is_complete"] is True
    assert updated["status"] == "draft"
    assert updated["revision"] == 2


def test_put_with_foreign_milestone_id_is_rejected(client, project):
    draft = create(client, project)
    body = {**FULL, "milestones": [{"id": "not-mine", "name": "X", "amount": "500"}]}
    response = client.put(draft_url(project), json=body, headers=rev(draft))
    assert response.status_code == 422


def test_sum_mismatch_is_reported_not_hidden(client, project):
    draft = create(client, project, {**FULL, "total_amount": "600"})
    codes = [i["code"] for i in draft["validation"]["issues"]]
    assert codes == ["MILESTONE_SUM_MISMATCH"]
    assert draft["validation"]["is_complete"] is False
    assert draft["milestone_sum"] == "500.00"


def test_milestone_exceeding_total_is_reported(client, project):
    body = {**FULL, "total_amount": "200", "milestones": [{"name": "Big", "amount": "300"}]}
    codes = {i["code"] for i in create(client, project, body)["validation"]["issues"]}
    assert {"MILESTONE_EXCEEDS_TOTAL", "MILESTONE_SUM_MISMATCH"} <= codes


def test_missing_milestone_amount_is_reported_and_no_sum(client, project):
    body = {**FULL, "milestones": [{"name": "Design", "amount": "250"}, {"name": "Build"}]}
    draft = create(client, project, body)
    assert "MILESTONE_AMOUNT_MISSING" in {i["code"] for i in draft["validation"]["issues"]}
    assert draft["milestone_sum"] is None


def test_decimal_sum_is_exact(client, project):
    body = {**FULL, "total_amount": "0.30", "milestones": [{"name": "A", "amount": "0.10"}, {"name": "B", "amount": "0.20"}]}
    draft = create(client, project, body)
    assert draft["milestone_sum"] == "0.30"
    assert draft["validation"]["is_complete"] is True


@pytest.mark.parametrize(
    "field,value",
    [
        ("total_amount", "0"),
        ("total_amount", "-5"),
        ("total_amount", "abc"),
        ("total_amount", "1e3"),
        ("total_amount", "10.123"),
        ("total_amount", "NaN"),
        ("total_amount", "٥٠٠"),  # non-ASCII digits
        ("total_amount", "５００"),
        ("currency", "XYZ"),
        ("currency", "dollars"),
        ("revision_allowance", True),
        ("revision_allowance", "2"),
        ("revision_allowance", 2.0),
        ("revision_allowance", 2.5),
    ],
)
def test_invalid_financial_values_are_rejected(client, project, field, value):
    response = client.post(draft_url(project), json={**FULL, field: value})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"
    # Nothing was created.
    assert client.get(draft_url(project)).status_code == 404


def test_json_number_amounts_are_rejected(client, project):
    response = client.post(draft_url(project), json={**FULL, "total_amount": 500.1})
    assert response.status_code == 422


def test_zero_decimal_currency_rejects_fractions(client, project):
    body = {**FULL, "currency": "JPY", "total_amount": "50000.50", "milestones": [{"name": "A", "amount": "50000.50"}]}
    assert client.post(draft_url(project), json=body).status_code == 422
    ok = create(client, project, {**body, "total_amount": "50000", "milestones": [{"name": "A", "amount": "50000"}]})
    assert ok["total_amount"] == "50000"


def test_currency_change_revalidates_existing_milestone_amounts(client, project):
    draft = create(client, project, {**FULL, "milestones": [{"name": "A", "amount": "250.50"}], "total_amount": "250.50"})
    m = draft["milestones"][0]
    body = {**FULL, "currency": "JPY", "total_amount": "250", "milestones": [{"id": m["id"], "name": "A", "amount": m["amount"]}]}
    response = client.put(draft_url(project), json=body, headers=rev(draft))
    assert response.status_code == 422
    assert response.json()["error"]["fields"][0]["field"] == "milestones.0.amount"
    after = client.get(draft_url(project)).json()
    assert after["currency"] == "USD" and after["milestones"][0]["amount"] == "250.50"


@pytest.mark.parametrize("name", ["​", "​‍", "﻿", "   ", "́"])
def test_invisible_milestone_names_are_rejected(client, project, name):
    body = {**FULL, "milestones": [{"name": name, "amount": "500"}]}
    response = client.post(draft_url(project), json=body)
    assert response.status_code == 422
    assert response.json()["error"]["fields"][0]["field"].startswith("milestones.0.name")


def test_milestone_currency_must_match_draft(client, project):
    body = {**FULL, "milestones": [{"name": "A", "amount": "500", "currency": "EUR"}]}
    response = client.post(draft_url(project), json=body)
    assert response.status_code == 422
    assert response.json()["error"]["fields"][0]["field"] == "milestones.0.currency"


def test_milestone_add_update_reorder_delete(client, project):
    draft = create(client, project)
    base = draft_url(project) + "/milestones"

    added = client.post(base, json={"name": "Launch", "amount": "100", "position": 0}, headers=rev(draft))
    assert added.status_code == 201
    ms = added.json()["milestones"]
    assert [m["name"] for m in ms] == ["Launch", "Design", "Build"]
    assert [m["position"] for m in ms] == [0, 1, 2]
    assert "MILESTONE_SUM_MISMATCH" in {i["code"] for i in added.json()["validation"]["issues"]}
    launch_id = ms[0]["id"]

    patched = client.patch(f"{base}/{launch_id}", json={"amount": "50.5", "description": "Go live"}, headers=rev(added.json()))
    assert patched.status_code == 200
    launch = next(m for m in patched.json()["milestones"] if m["id"] == launch_id)
    assert launch["amount"] == "50.50" and launch["description"] == "Go live" and launch["name"] == "Launch"

    order = [m["id"] for m in reversed(patched.json()["milestones"])]
    reordered = client.put(f"{base}/order", json={"milestone_ids": order}, headers=rev(patched.json()))
    assert reordered.status_code == 200
    assert [m["id"] for m in reordered.json()["milestones"]] == order

    deleted = client.delete(f"{base}/{launch_id}", headers=rev(reordered.json()))
    assert deleted.status_code == 200
    remaining = deleted.json()["milestones"]
    assert launch_id not in {m["id"] for m in remaining}
    assert [m["position"] for m in remaining] == [0, 1]
    assert deleted.json()["validation"]["is_complete"] is True
    # create=1, then four successful writes.
    assert deleted.json()["revision"] == 5


def test_milestone_patch_validates_amount_and_can_clear_it(client, project):
    draft = create(client, project)
    mid = draft["milestones"][0]["id"]
    url = draft_url(project) + f"/milestones/{mid}"
    assert client.patch(url, json={"amount": "-1"}, headers=rev(draft)).status_code == 422
    assert client.patch(url, json={"currency": "EUR"}, headers=rev(draft)).status_code == 422
    cleared = client.patch(url, json={"amount": None}, headers=rev(draft)).json()
    assert cleared["milestones"][0]["amount"] is None
    assert "MILESTONE_AMOUNT_MISSING" in {i["code"] for i in cleared["validation"]["issues"]}


def test_bad_reorder_and_unknown_milestone(client, project):
    draft = create(client, project)
    base = draft_url(project) + "/milestones"
    ids = [m["id"] for m in draft["milestones"]]
    h = rev(draft)
    assert client.put(f"{base}/order", json={"milestone_ids": ids[:1]}, headers=h).status_code == 422
    assert client.put(f"{base}/order", json={"milestone_ids": [ids[0], ids[0]]}, headers=h).status_code == 422
    assert client.patch(f"{base}/missing", json={"name": "x"}, headers=h).status_code == 404
    assert client.delete(f"{base}/missing", headers=h).status_code == 404


def test_cross_project_milestone_access_is_blocked(client, project):
    victim = create(client, project)
    other = make_project(client, title="Other", freelancer_name="F", client_name="C")
    other_auth = other["auth"]["freelancer"]
    other_draft = client.post(f"/api/projects/{other['id']}/draft", json=FULL, headers=other_auth).json()
    victim_mid = victim["milestones"][0]["id"]
    other_base = f"/api/projects/{other['id']}/draft/milestones"
    h = {**rev(other_draft), **other_auth}

    # The other project's own participant cannot reach the victim's milestones through their draft...
    assert client.patch(f"{other_base}/{victim_mid}", json={"amount": "1"}, headers=h).status_code == 404
    assert client.delete(f"{other_base}/{victim_mid}", headers=h).status_code == 404
    order = [victim_mid, other_draft["milestones"][1]["id"]]
    assert client.put(f"{other_base}/order", json={"milestone_ids": order}, headers=h).status_code == 422
    body = {**FULL, "milestones": [{"id": victim_mid, "name": "Stolen", "amount": "1"}]}
    assert client.put(f"/api/projects/{other['id']}/draft", json=body, headers=h).status_code == 422
    # ...nor directly through the victim project's URLs.
    victim_h = {**rev(victim), **other_auth}
    assert client.get(draft_url(project), headers=other_auth).status_code == 404
    assert client.patch(f"{draft_url(project)}/milestones/{victim_mid}", json={"amount": "1"}, headers=victim_h).status_code == 404

    assert client.get(draft_url(project)).json() == victim
    assert client.get(f"/api/projects/{other['id']}/draft", headers=other_auth).json()["revision"] == 1


def test_apply_milestone_sum_requires_confirmation(client, project):
    body = {**FULL, "total_amount": "600", "milestones": [{"name": "A", "amount": "199.99"}, {"name": "B", "amount": "0.01"}]}
    draft = create(client, project, body)
    url = draft_url(project) + "/apply-milestone-sum"

    # The sum is offered as a suggestion; the stored total is untouched.
    assert draft["milestone_sum"] == "200.00" and draft["total_amount"] == "600.00"
    for unconfirmed in (None, {}, {"confirm": False}, {"confirm": "yes"}):
        r = client.post(url, json=unconfirmed, headers=rev(draft)) if unconfirmed is not None else client.post(url, headers=rev(draft))
        assert r.status_code == 422
    unchanged = client.get(draft_url(project)).json()
    assert unchanged["total_amount"] == "600.00" and unchanged["revision"] == 1
    assert "MILESTONE_SUM_MISMATCH" in {i["code"] for i in unchanged["validation"]["issues"]}

    applied = client.post(url, json={"confirm": True}, headers=rev(draft))
    assert applied.status_code == 200
    assert applied.json()["total_amount"] == "200.00"
    assert applied.json()["validation"]["is_complete"] is True  # validation re-run
    assert applied.json()["revision"] == 2


def test_apply_milestone_sum_refuses_when_amounts_missing(client, project):
    draft = create(client, project, {**FULL, "milestones": [{"name": "A"}]})
    response = client.post(draft_url(project) + "/apply-milestone-sum", json={"confirm": True}, headers=rev(draft))
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "CANNOT_APPLY_SUM"


def test_draft_status_cannot_be_set_by_client(client, project):
    response = client.post(draft_url(project), json={**FULL, "status": "approved"})
    assert response.status_code == 422
    draft = create(client, project)
    response = client.put(draft_url(project), json={**FULL, "status": "frozen"}, headers=rev(draft))
    assert response.status_code == 422
    assert client.get(draft_url(project)).json()["status"] == "draft"


def test_client_cannot_set_origin_or_provenance(client, project):
    draft = create(client, project)
    for extra in ({"origin": "ai_assisted"}, {"provenance": {}}):
        response = client.put(draft_url(project), json={**FULL, **extra}, headers=rev(draft))
        assert response.status_code == 422
