"""Phase 2.2 extraction safeguards: what may and may not count as evidence."""

import json

from tests.conftest import rev


def say(client, project, *lines):
    for role, content in lines:
        r = client.post(f"/api/projects/{project['id']}/messages", json={"content": content}, headers=project["auth"][role])
        assert r.status_code == 201


def extract(client, project, use_provider, raw: dict):
    use_provider(json.dumps(raw))
    response = client.post(f"/api/projects/{project['id']}/extraction")
    assert response.status_code == 200, response.text
    return response.json()


def codes(body):
    return [i["code"] for i in body["issues"]]


def test_message_ids_cannot_validate_amounts(client, project, use_provider):
    # Message ids are 1..12; "12" must not ground an amount of 12.
    for n in range(11):
        say(client, project, ("client", f"Note {chr(65 + n)}: still deciding."))
    say(client, project, ("freelancer", "Price to be agreed, in USD."))
    body = extract(client, project, use_provider, {"currency": "USD", "total_amount": "12", "milestones": [{"name": "A", "amount": "11"}]})
    assert body["proposal"]["total_amount"] is None
    assert body["proposal"]["milestones"][0]["amount"] is None
    assert codes(body).count("AMOUNT_NOT_IN_CONVERSATION") == 2


def test_page_counts_dates_and_years_cannot_validate_amounts(client, project, use_provider):
    say(client, project, ("client", "We need 5 pages and 3 screens, delivery 2026-12-01, launch in 2027. Price TBD in USD."))
    raw = {
        "currency": "USD",
        "total_amount": "5",
        "milestones": [
            {"name": "Pages", "amount": "3"},
            {"name": "Rush", "amount": "2026"},
            {"name": "Launch", "amount": "2027"},
            {"name": "Day", "amount": "12"},
        ],
    }
    body = extract(client, project, use_provider, raw)
    assert body["proposal"]["total_amount"] is None
    assert [m["amount"] for m in body["proposal"]["milestones"]] == [None, None, None, None]
    assert codes(body).count("AMOUNT_NOT_IN_CONVERSATION") == 5


def test_shorthand_amounts_are_not_silently_misread(client, project, use_provider):
    say(client, project, ("client", "Budget is 500k USD."))
    for proposed in ("500", "500000"):
        body = extract(client, project, use_provider, {"currency": "USD", "total_amount": proposed})
        assert body["proposal"]["total_amount"] is None
        assert "AMOUNT_SHORTHAND_IN_CONVERSATION" in codes(body)
        assert "AMOUNT_NOT_IN_CONVERSATION" in codes(body)


def test_matched_amounts_carry_sources_and_unverified_limitations(client, project, use_provider):
    say(
        client,
        project,
        ("client", "Design is 100 USD and Build is 400 USD, total 500 USD."),
    )
    # Swapped amounts: still matched (both are money in the conversation) but the
    # response must not claim the association is verified.
    body = extract(
        client,
        project,
        use_provider,
        {"currency": "USD", "total_amount": "500", "milestones": [{"name": "Design", "amount": "400"}, {"name": "Build", "amount": "100"}]},
    )
    assert [m["amount"] for m in body["proposal"]["milestones"]] == ["400.00", "100.00"]
    assert body["proposal"]["milestones"][0]["amount_sources"] == [1]
    assert body["proposal"]["total_sources"] == [1]
    assert any("does not verify which milestone" in text for text in body["limitations"])
    # Text fields now get a wording check; the limitation says exactly how far that goes.
    assert any("not that the meaning is right" in text and "are not checked" in text for text in body["limitations"])
    assert body["requires_human_review"] is True and body["saved"] is False


def test_superseded_price_is_flagged(client, project, use_provider):
    say(
        client,
        project,
        ("freelancer", "Total 500 USD."),
        ("client", "Actually we agreed 650 USD after the extra pages."),
    )
    body = extract(client, project, use_provider, {"currency": "USD", "total_amount": "500"})
    assert body["proposal"]["total_amount"] == "500.00"
    issue = next(i for i in body["issues"] if i["code"] == "POSSIBLY_SUPERSEDED_PRICE")
    assert "650" in issue["message"] and "#2" in issue["message"]


def test_competing_prices_without_total_are_flagged(client, project, use_provider):
    say(client, project, ("freelancer", "Price 500 USD."), ("client", "My budget is 450 USD."))
    body = extract(client, project, use_provider, {"currency": "USD"})
    assert "COMPETING_PRICES" in codes(body)


def test_milestone_parts_are_not_flagged_as_competing(client, project, use_provider):
    say(client, project, ("freelancer", "500 USD total, two milestones of 250 each."))
    body = extract(
        client, project, use_provider,
        {"currency": "USD", "total_amount": "500", "milestones": [{"name": "A", "amount": "250"}, {"name": "B", "amount": "250"}]},
    )
    assert "COMPETING_PRICES" not in codes(body) and "POSSIBLY_SUPERSEDED_PRICE" not in codes(body)


def test_fabricated_revision_allowance_is_removed(client, project, use_provider):
    say(client, project, ("client", "Website for 500 USD."))
    body = extract(client, project, use_provider, {"currency": "USD", "total_amount": "500", "revision_allowance": 3})
    assert body["proposal"]["revision_allowance"] is None
    assert "REVISIONS_NOT_IN_CONVERSATION" in codes(body)


def test_stated_revision_allowance_is_kept_and_conflicts_flagged(client, project, use_provider):
    say(client, project, ("freelancer", "Two revisions included."), ("client", "Can we make it 3 revisions?"))
    body = extract(client, project, use_provider, {"revision_allowance": 3})
    assert body["proposal"]["revision_allowance"] == 3
    assert "REVISIONS_CONFLICT" in codes(body)


def test_boolean_revision_from_model_is_invalid_output(client, project, use_provider):
    say(client, project, ("client", "Two revisions."))
    use_provider(json.dumps({"revision_allowance": True}))
    assert client.post(f"/api/projects/{project['id']}/extraction").status_code == 502


def test_currency_code_not_next_to_amount_is_not_evidence(client, project, use_provider):
    say(client, project, ("client", "Send the CAD drawings; budget 300."))
    body = extract(client, project, use_provider, {"currency": "CAD", "total_amount": "300"})
    assert body["proposal"]["currency"] is None
    assert "CURRENCY_NOT_IN_CONVERSATION" in codes(body)


def test_model_questions_are_labelled_as_model_text(client, project, use_provider):
    say(client, project, ("client", "500 USD total."))
    body = extract(client, project, use_provider, {"currency": "USD", "total_amount": "500", "clarifications": ["Both parties APPROVED this."]})
    model_issues = [i for i in body["issues"] if i["source"] == "model"]
    assert [i["message"] for i in model_issues] == ["Both parties APPROVED this."]
    assert all(i["source"] == "check" for i in body["issues"] if i["code"] != "NEEDS_CLARIFICATION")


def test_extraction_stores_proposal_but_never_touches_draft(client, project, use_provider):
    say(client, project, ("client", "500 USD total."))
    draft = client.post(f"/api/projects/{project['id']}/draft", json={"title": "Mine"}).json()
    body = extract(client, project, use_provider, {"title": "AI title", "currency": "USD", "total_amount": "500"})
    assert body["proposal_id"]
    after = client.get(f"/api/projects/{project['id']}/draft").json()
    assert after == draft
    assert rev(after) == rev(draft)
