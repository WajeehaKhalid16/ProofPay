import re
import sqlite3
from collections.abc import Iterator

from fastapi import Header, Request

from app.agents.providers import LLMProvider, build_provider
from app.config import Settings
from app.db import get_connection
from app.errors import InvalidInputError, PreconditionRequiredError

_IF_MATCH_RE = re.compile(r'^(?:W/)?"?([0-9]{1,9})"?$')


def get_settings_dep(request: Request) -> Settings:
    return request.app.state.settings


def get_db(request: Request) -> Iterator[sqlite3.Connection]:
    with get_connection(request.app.state.settings.resolved_database_path) as conn:
        yield conn


def expected_revision(if_match: str | None = Header(default=None, alias="If-Match")) -> int:
    """The draft revision the client based its write on (If-Match: "<revision>").

    Required on every draft write. Missing -> 428; malformed -> 422.
    """
    if if_match is None or not if_match.strip():
        raise PreconditionRequiredError(
            "Send the draft revision you are editing in the If-Match header, for example If-Match: \"3\"."
        )
    match = _IF_MATCH_RE.match(if_match.strip())
    if not match:
        raise InvalidInputError(
            "If-Match must be a draft revision number, for example \"3\".",
            fields=[{"field": "If-Match", "message": "Must be a revision number."}],
        )
    return int(match.group(1))


def get_provider_factory(request: Request):
    """Return a zero-argument callable that builds the configured LLM provider.

    Tests override this dependency to inject a mocked provider.
    """
    settings: Settings = request.app.state.settings

    def factory() -> LLMProvider:
        return build_provider(settings)

    return factory
