from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.api.deps import get_provider_factory
from app.config import Settings
from app.main import create_app


@pytest.fixture
def test_settings(tmp_path: Path) -> Settings:
    # _env_file=None: tests never read the developer's real .env.
    # llm_provider="none": no test can reach a real model by accident.
    # allowed_hosts includes "testserver", the Host header FastAPI's TestClient sends.
    return Settings(
        _env_file=None,
        database_path=str(tmp_path / "nested" / "test.db"),
        llm_provider="none",
        allowed_hosts="testserver,localhost,127.0.0.1",
    )


@pytest.fixture
def client(test_settings: Settings):
    with TestClient(create_app(test_settings)) as c:  # `with` runs startup/shutdown
        yield c


class FakeProvider:
    """Mocked LLM. `raw` is a fixed answer, or a callable(system, user) -> str.
    Records every call so tests can inspect exactly what the model was sent."""

    name = "fake"
    model = "fake-model"

    def __init__(self, raw=None, error: Exception | None = None):
        self.raw = raw
        self.error = error
        self.calls: list[dict] = []

    def generate_json(self, system: str, user: str, schema: dict) -> str:
        self.calls.append({"system": system, "user": user, "schema": schema})
        if self.error:
            raise self.error
        return self.raw(system, user) if callable(self.raw) else self.raw


@pytest.fixture
def use_provider(client):
    """Install a FakeProvider for all AI endpoints: use_provider(raw=...)."""

    def install(raw=None, error: Exception | None = None) -> FakeProvider:
        provider = FakeProvider(raw, error)
        client.app.dependency_overrides[get_provider_factory] = lambda: (lambda: provider)
        return provider

    yield install
    client.app.dependency_overrides.clear()


def rev(draft: dict) -> dict:
    """If-Match header for the revision of a draft response."""
    return {"If-Match": f'"{draft["revision"]}"'}


def make_project(
    client,
    title: str = "Website redesign",
    freelancer_name: str = "Demo Freelancer",
    client_name: str = "Demo Client",
) -> dict:
    """Create a project and sign in both participants.

    Returns the project dict plus 'access_keys', 'tokens' and 'auth'
    (auth[role] is the Authorization header for that participant).
    """
    response = client.post(
        "/api/projects",
        json={
            "title": title,
            "description": "Five-page responsive site",
            "freelancer_name": freelancer_name,
            "client_name": client_name,
        },
    )
    assert response.status_code == 201, response.text
    body = response.json()
    project = body["project"]
    project["access_keys"] = body["access_keys"]
    project["tokens"], project["auth"] = {}, {}
    for role, key in body["access_keys"].items():
        session = client.post("/api/sessions", json={"access_key": key})
        assert session.status_code == 201, session.text
        project["tokens"][role] = session.json()["token"]
        project["auth"][role] = {"Authorization": f"Bearer {project['tokens'][role]}"}
    project["participant_ids"] = {p["role"]: p["id"] for p in project["participants"]}
    return project


def say(client, project: dict, role: str, content: str) -> dict:
    """Post a message as the given participant (using their own session)."""
    response = client.post(f"/api/projects/{project['id']}/messages", json={"content": content}, headers=project["auth"][role])
    assert response.status_code == 201, response.text
    return response.json()


@pytest.fixture
def paypal(client):
    """Install a PayPal client whose HTTP calls go to an in-memory FakePayPal."""
    from app.paypal.client import PayPalClient
    from app.paypal.config import PayPalConfig
    from tests.fake_paypal import BASE, FakePayPal

    fake = FakePayPal()
    config = PayPalConfig(BASE, "test-client", "test-secret", 5, "WH-TEST", True)
    client.app.state.paypal_client = PayPalClient(config, transport=fake)
    yield fake
    client.app.state.paypal_client = None


APPROVED_TERMS = {
    "title": "Website redesign",
    "scope": "Five responsive pages",
    "deliverables": ["Five pages"],
    "currency": "USD",
    "total_amount": "500",
    "milestones": [{"name": "Design", "amount": "250"}, {"name": "Build", "amount": "250"}],
}


def approve_agreement(client, project: dict, terms: dict | None = None, client_email: str | None = "client@example.com") -> dict:
    """Client sets an invoice email, freelancer drafts and freezes, both approve. Returns the version."""
    if client_email is not None:
        r = client.put("/api/session/billing-email", json={"billing_email": client_email}, headers=project["auth"]["client"])
        assert r.status_code == 200, r.text
    base = f"/api/projects/{project['id']}"
    f = project["auth"]["freelancer"]
    current = client.get(f"{base}/draft", headers=f)
    if current.status_code == 404:
        d = client.post(f"{base}/draft", json=terms or APPROVED_TERMS, headers=f).json()
    else:
        d = client.put(f"{base}/draft", json=terms or APPROVED_TERMS, headers={**f, **rev(current.json())}).json()
    v = client.post(f"{base}/versions", json={"confirm": True}, headers={**f, **rev(d)})
    assert v.status_code == 201, v.text
    v = v.json()
    for role in ("freelancer", "client"):
        r = client.post(f"{base}/versions/{v['version_no']}/approvals", json={"confirm": True, "content_hash": v["content_hash"]},
                        headers=project["auth"][role])
        assert r.status_code == 201, r.text
    return client.get(f"{base}/versions/{v['version_no']}", headers=f).json()


@pytest.fixture
def project(client) -> dict:
    """A project whose freelancer session is the client's default Authorization."""
    p = make_project(client)
    client.headers["Authorization"] = p["auth"]["freelancer"]["Authorization"]
    return p
