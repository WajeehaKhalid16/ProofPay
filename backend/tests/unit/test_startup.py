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


def test_only_phase_one_routes_are_exposed(client):
    paths = set(client.get("/openapi.json").json()["paths"])
    assert paths == {"/api/health"}


def test_relative_database_path_resolves_under_repo_root(tmp_path):
    from app.config import REPO_ROOT

    settings = Settings(_env_file=None, database_path="data/x.db")
    assert settings.resolved_database_path == REPO_ROOT / "data" / "x.db"


def test_cors_origins_parse_from_comma_separated_string():
    settings = Settings(_env_file=None, cors_origins=" http://a:1 , http://b:2 ,")
    assert settings.cors_origin_list == ["http://a:1", "http://b:2"]
