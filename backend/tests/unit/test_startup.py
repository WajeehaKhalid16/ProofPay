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


def test_only_phase_one_to_six_routes_are_exposed(client):
    paths = set(client.get("/openapi.json").json()["paths"])
    p = "/api/projects/{project_id}"
    assert paths == {
        "/api/health",
        "/api/ai/status",
        "/api/projects",
        "/api/sessions",
        "/api/session",
        p,
        f"{p}/messages",
        f"{p}/draft",
        f"{p}/draft/apply-milestone-sum",
        f"{p}/draft/review-ai-fields",
        f"{p}/draft/milestones",
        f"{p}/draft/milestones/order",
        f"{p}/draft/milestones/{{milestone_id}}",
        f"{p}/draft/from-version/{{version_no}}",
        f"{p}/extraction",
        # Phase 3
        f"{p}/versions",
        f"{p}/versions/verify",
        f"{p}/versions/{{version_no}}",
        f"{p}/versions/{{version_no}}/approvals",
        f"{p}/agreement/status",
        f"{p}/agreement/approved",
        # Phase 4
        f"{p}/memories",
        f"{p}/memories/search",
        f"{p}/memories/extract",
        f"{p}/memories/review",
        f"{p}/memories/{{memory_id}}",
        f"{p}/memories/{{memory_id}}/history",
        f"{p}/assistant/ask",
        f"{p}/assistant/turns",
        f"{p}/assistant/turns/{{turn_id}}/evidence",
        # Phase 5 + 6
        "/api/session/billing-email",
        f"{p}/payments/balances",
        f"{p}/payments/requests",
        f"{p}/payments/decisions",
        f"{p}/payments/decisions/{{decision_id}}",
        f"{p}/payments/invoices",
        f"{p}/payments/invoices/{{operation_id}}",
        f"{p}/payments/invoices/{{operation_id}}/submit",
        f"{p}/payments/invoices/{{operation_id}}/refresh",
        f"{p}/payments/invoices/{{operation_id}}/cancel",
        f"{p}/payments/agent",
        f"{p}/payments/invoices/{{operation_id}}/braintree/pay",
        f"{p}/payments/invoices/{{operation_id}}/braintree/refresh",
        f"{p}/payments/braintree/check",
        "/api/braintree/status",
        "/api/paypal/status",
        "/api/paypal/webhook",
        # Phase 7
        f"{p}/audit/timeline",
        f"{p}/audit/decisions/{{decision_id}}",
        f"{p}/audit/export",
    }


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
