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
    """Mocked LLM: returns a fixed raw answer and records what it was sent."""

    name = "fake"
    model = "fake-model"

    def __init__(self, raw: str | None = None, error: Exception | None = None):
        self.raw = raw
        self.error = error
        self.calls: list[dict] = []

    def generate_json(self, system: str, user: str, schema: dict) -> str:
        self.calls.append({"system": system, "user": user, "schema": schema})
        if self.error:
            raise self.error
        return self.raw


@pytest.fixture
def use_provider(client):
    """Install a FakeProvider for the extraction endpoint: use_provider(raw=...)."""

    def install(raw: str | None = None, error: Exception | None = None) -> FakeProvider:
        provider = FakeProvider(raw, error)
        client.app.dependency_overrides[get_provider_factory] = lambda: (lambda: provider)
        return provider

    yield install
    client.app.dependency_overrides.clear()


def rev(draft: dict) -> dict:
    """If-Match header for the revision of a draft response."""
    return {"If-Match": f'"{draft["revision"]}"'}


@pytest.fixture
def project(client) -> dict:
    response = client.post(
        "/api/projects",
        json={
            "title": "Website redesign",
            "description": "Five-page responsive site",
            "freelancer_name": "Demo Freelancer",
            "client_name": "Demo Client",
        },
    )
    assert response.status_code == 201
    return response.json()
