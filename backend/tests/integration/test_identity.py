"""Demo identities and server-side sessions (Phase 3)."""

import hashlib
import sqlite3

from app.config import Settings
from app.db import get_connection
from app.identity.service import issue_access_keys
from tests.conftest import make_project


def test_project_creation_returns_two_distinct_one_time_keys(client):
    response = client.post("/api/projects", json={"title": "T", "freelancer_name": "Fay", "client_name": "Cal"})
    body = response.json()
    keys = body["access_keys"]
    assert set(keys) == {"freelancer", "client"} and keys["freelancer"] != keys["client"]
    assert all(k.startswith("ppk_") and len(k) > 40 for k in keys.values())
    assert "shown only once" in body["notice"]
    # Keys are never returned again.
    session = client.post("/api/sessions", json={"access_key": keys["client"]}).json()
    project = client.get(f"/api/projects/{body['project']['id']}", headers={"Authorization": f"Bearer {session['token']}"}).json()
    assert keys["client"] not in str(project) and keys["freelancer"] not in str(project)


def test_only_hashes_of_keys_and_tokens_are_stored(client, project, test_settings: Settings):
    with get_connection(test_settings.resolved_database_path) as conn:
        stored = " ".join(
            str(tuple(r)) for t in ("participants", "sessions") for r in conn.execute(f"SELECT * FROM {t}").fetchall()
        )
    for secret in [*project["access_keys"].values(), *project["tokens"].values()]:
        assert secret not in stored
        assert hashlib.sha256(secret.encode()).hexdigest() in stored


def test_session_identifies_the_participant(client, project):
    me = client.get("/api/session", headers=project["auth"]["client"]).json()
    assert me["participant"]["role"] == "client"
    assert me["participant"]["display_name"] == "Demo Client"
    assert me["project_id"] == project["id"]


def test_requests_without_valid_session_are_rejected(client, project):
    url = f"/api/projects/{project['id']}/draft"
    for headers in ({"Authorization": ""}, {"Authorization": "Bearer not-a-real-token-123"}, {"Authorization": "Basic abc"}):
        response = client.get(url, headers=headers)
        assert response.status_code == 401
        assert response.json()["error"]["code"] in {"AUTH_REQUIRED", "SESSION_INVALID"}
    assert client.post("/api/sessions", json={"access_key": "ppk_wrong"}).status_code == 401


def test_sign_out_revokes_the_session(client, project):
    h = project["auth"]["client"]
    assert client.delete("/api/session", headers=h).status_code == 204
    assert client.get(f"/api/projects/{project['id']}", headers=h).status_code == 401
    # The other participant is unaffected.
    assert client.get(f"/api/projects/{project['id']}", headers=project["auth"]["freelancer"]).status_code == 200


def test_expired_sessions_are_rejected(client, project, test_settings):
    with get_connection(test_settings.resolved_database_path) as conn:
        conn.execute("UPDATE sessions SET expires_at = '2000-01-01T00:00:00Z'")
    response = client.get(f"/api/projects/{project['id']}")
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "SESSION_EXPIRED"


def test_project_isolation_for_every_project_route(client, project):
    other = make_project(client, title="Other")
    foreign = other["auth"]["client"]
    pid = project["id"]
    for method, path in [
        ("GET", f"/api/projects/{pid}"),
        ("GET", f"/api/projects/{pid}/messages"),
        ("GET", f"/api/projects/{pid}/draft"),
        ("GET", f"/api/projects/{pid}/versions"),
        ("GET", f"/api/projects/{pid}/versions/verify"),
        ("GET", f"/api/projects/{pid}/agreement/status"),
        ("GET", f"/api/projects/{pid}/agreement/approved"),
        ("POST", f"/api/projects/{pid}/extraction"),
    ]:
        assert client.request(method, path, headers=foreign).status_code == 404, path
    # The session's own project list contains only its project.
    assert [p["id"] for p in client.get("/api/projects", headers=foreign).json()["projects"]] == [other["id"]]


def test_cli_key_rotation_revokes_old_sessions(client, project, test_settings):
    with get_connection(test_settings.resolved_database_path) as conn:
        keys = issue_access_keys(conn, project["id"])
    assert client.get(f"/api/projects/{project['id']}").status_code == 401
    assert client.post("/api/sessions", json={"access_key": project["access_keys"]["client"]}).status_code == 401
    assert client.post("/api/sessions", json={"access_key": keys["client"]}).status_code == 201


def test_message_participant_must_match_role_at_database_level(client, project, test_settings):
    with get_connection(test_settings.resolved_database_path) as conn:
        try:
            conn.execute(
                "INSERT INTO messages (project_id, role, participant_id, content, created_at) VALUES (?, 'client', ?, 'x', 't')",
                (project["id"], project["participant_ids"]["freelancer"]),
            )
            raised = False
        except sqlite3.IntegrityError:
            raised = True
    assert raised
