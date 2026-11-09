from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


@pytest.fixture
def test_settings(tmp_path: Path) -> Settings:
    # _env_file=None: tests never read the developer's real .env.
    return Settings(_env_file=None, database_path=str(tmp_path / "nested" / "test.db"))


@pytest.fixture
def client(test_settings: Settings):
    with TestClient(create_app(test_settings)) as c:  # `with` runs startup/shutdown
        yield c
