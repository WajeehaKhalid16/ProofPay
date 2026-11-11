from fastapi.testclient import TestClient

from app.config import Settings
from app.main import app as module_app
from app.main import create_app


def test_startup_initializes_database(test_settings):
    db_path = test_settings.resolved_database_path
    assert not db_path.exists()
    with TestClient(create_app(test_settings)):
        assert db_path.exists()


def test_module_level_app_is_importable():
    assert module_app.title == "ProofPay API"


def test_only_phase_one_and_two_routes_are_exposed(client):
    paths = set(client.get("/openapi.json").json()["paths"])
    assert paths == {
        "/api/health",
        "/api/ai/status",
        "/api/projects",
        "/api/projects/{project_id}",
        "/api/projects/{project_id}/messages",
        "/api/projects/{project_id}/draft",
        "/api/projects/{project_id}/draft/apply-milestone-sum",
        "/api/projects/{project_id}/draft/review-ai-fields",
        "/api/projects/{project_id}/draft/milestones",
        "/api/projects/{project_id}/draft/milestones/order",
        "/api/projects/{project_id}/draft/milestones/{milestone_id}",
        "/api/projects/{project_id}/extraction",
    }
    joined = " ".join(paths)
    for later in ("approve", "version", "invoice", "gateway", "paypal", "memory"):
        assert later not in joined


def test_untrusted_host_headers_are_rejected(client):
    for host in ("attacker.example", "evil.localhost.example", "127.0.0.2", "localhost.attacker.example"):
        response = client.get("/api/health", headers={"Host": host})
        assert response.status_code == 400
        assert response.json()["error"]["code"] == "INVALID_HOST"
    for host in ("localhost:8000", "127.0.0.1:5173", "testserver"):
        assert client.get("/api/health", headers={"Host": host}).status_code == 200


def test_default_allowed_hosts_are_local_only():
    from app.config import Settings

    assert Settings(_env_file=None).allowed_host_list == ["localhost", "127.0.0.1", "[::1]"]


def test_relative_database_path_resolves_under_repo_root(tmp_path):
    from app.config import REPO_ROOT

    settings = Settings(_env_file=None, database_path="data/x.db")
    assert settings.resolved_database_path == REPO_ROOT / "data" / "x.db"


def test_cors_origins_parse_from_comma_separated_string():
    settings = Settings(_env_file=None, cors_origins=" http://a:1 , http://b:2 ,")
    assert settings.cors_origin_list == ["http://a:1", "http://b:2"]
