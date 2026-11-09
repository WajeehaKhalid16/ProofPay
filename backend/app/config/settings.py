"""Centralized application settings.

Values come from environment variables, optionally loaded from the
repository-root ``.env`` file. No secrets are hardcoded here, and settings are
never returned by any API endpoint.

PayPal credentials are deliberately NOT modelled in this phase. When PayPal
integration is added, those credentials must be readable only by the
Authorization Gateway, never by the frontend or the payment agent.
"""

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

# settings.py -> config -> app -> backend -> <repo root>
REPO_ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=REPO_ROOT / ".env",
        env_file_encoding="utf-8",
        # .env also holds variables for other components (frontend, future
        # PayPal keys). Ignore anything this model does not declare.
        extra="ignore",
    )

    app_env: str = Field(default="development")

    # Path to the SQLite database file. Relative paths are resolved against
    # the repository root so the location does not depend on the current
    # working directory.
    database_path: str = Field(default="data/proofpay.db")

    # Comma-separated list of origins allowed to call the API from a browser.
    cors_origins: str = Field(default="http://localhost:5173,http://127.0.0.1:5173")

    @property
    def resolved_database_path(self) -> Path:
        path = Path(self.database_path).expanduser()
        if not path.is_absolute():
            path = REPO_ROOT / path
        return path

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
