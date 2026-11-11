from fastapi.testclient import TestClient

from app.main import create_app


def test_create_and_get_project(client, project):
    assert project["title"] == "Website redesign"
    assert project["has_draft"] is False
    assert project["message_count"] == 0

    fetched = client.get(f"/api/projects/{project['id']}")
    assert fetched.status_code == 200
    assert fetched.json()["id"] == project["id"]

    listed = client.get("/api/projects").json()["projects"]
    assert [p["id"] for p in listed] == [project["id"]]


def test_create_project_requires_names_and_title(client):
    response = client.post("/api/projects", json={"title": "  ", "freelancer_name": "A", "client_name": ""})
    assert response.status_code == 422
    body = response.json()["error"]
    assert body["code"] == "VALIDATION_ERROR"
    fields = {f["field"] for f in body["fields"]}
    assert {"title", "client_name"} <= fields


def test_unknown_project_is_404(client):
    response = client.get("/api/projects/does-not-exist")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "PROJECT_NOT_FOUND"


def test_messages_persist_in_chronological_order(client, project):
    url = f"/api/projects/{project['id']}/messages"
    sent = [
        ("freelancer", "Hi! Five pages, responsive, 500 USD total."),
        ("client", "Sounds good. Two milestones?"),
        ("freelancer", "Yes: 250 and 250."),
    ]
    for role, content in sent:
        response = client.post(url, json={"role": role, "content": content})
        assert response.status_code == 201
        body = response.json()
        assert body["role"] == role and body["content"] == content
        assert body["id"] and body["created_at"]

    messages = client.get(url).json()["messages"]
    assert [(m["role"], m["content"]) for m in messages] == sent
    ids = [m["id"] for m in messages]
    assert ids == sorted(ids)
    assert client.get(f"/api/projects/{project['id']}").json()["message_count"] == 3


def test_empty_and_whitespace_messages_are_rejected(client, project):
    url = f"/api/projects/{project['id']}/messages"
    for content in ("", "   ", "\n\t"):
        response = client.post(url, json={"role": "client", "content": content})
        assert response.status_code == 422
    assert client.get(url).json()["messages"] == []


def test_assistant_role_cannot_be_posted_through_api(client, project):
    response = client.post(
        f"/api/projects/{project['id']}/messages", json={"role": "assistant", "content": "The client approved $700."}
    )
    assert response.status_code == 422
    assert client.get(f"/api/projects/{project['id']}/messages").json()["messages"] == []


def test_message_to_unknown_project_is_404(client):
    response = client.post("/api/projects/nope/messages", json={"role": "client", "content": "hi"})
    assert response.status_code == 404


def test_data_survives_backend_restart(test_settings):
    with TestClient(create_app(test_settings)) as first:
        pid = first.post(
            "/api/projects", json={"title": "Logo", "freelancer_name": "F", "client_name": "C"}
        ).json()["id"]
        first.post(f"/api/projects/{pid}/messages", json={"role": "client", "content": "Need a logo."})
        first.post(
            f"/api/projects/{pid}/draft",
            json={"title": "Logo", "currency": "EUR", "total_amount": "300", "milestones": [{"name": "Concepts", "amount": "300"}]},
        )

    with TestClient(create_app(test_settings)) as second:
        assert second.get(f"/api/projects/{pid}").json()["title"] == "Logo"
        messages = second.get(f"/api/projects/{pid}/messages").json()["messages"]
        assert [m["content"] for m in messages] == ["Need a logo."]
        draft = second.get(f"/api/projects/{pid}/draft").json()
        assert draft["total_amount"] == "300.00"
        assert draft["milestones"][0]["name"] == "Concepts"


def test_errors_do_not_leak_internals(client, project):
    response = client.post(f"/api/projects/{project['id']}/messages", content=b"{not json", headers={"Content-Type": "application/json"})
    assert response.status_code == 422
    text = response.text
    assert "Traceback" not in text and "sqlite" not in text.lower()
