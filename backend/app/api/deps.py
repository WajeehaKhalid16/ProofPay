import re
import sqlite3
from collections.abc import Iterator
from typing import Annotated

from fastapi import Depends, Header, Request

from app.agents.providers import LLMProvider, build_provider
from app.config import Settings
from app.db import get_connection
from app.errors import InvalidInputError, NotFoundError, PreconditionRequiredError
from app.identity.service import Actor, AuthError, resolve_session

_IF_MATCH_RE = re.compile(r'^(?:W/)?"?([0-9]{1,9})"?$')
_BEARER_RE = re.compile(r"^Bearer\s+(\S{10,200})$", re.I)


def get_settings_dep(request: Request) -> Settings:
    return request.app.state.settings


def get_db(request: Request) -> Iterator[sqlite3.Connection]:
    with get_connection(request.app.state.settings.resolved_database_path) as conn:
        yield conn


def bearer_token(authorization: Annotated[str | None, Header()] = None) -> str:
    if not authorization or not authorization.strip():
        raise AuthError("Sign in with your access key to use this workspace.")
    match = _BEARER_RE.match(authorization.strip())
    if not match:
        raise AuthError("Send your session as 'Authorization: Bearer <token>'.", code="SESSION_INVALID")
    return match.group(1)


def current_actor(token: str = Depends(bearer_token), conn: sqlite3.Connection = Depends(get_db)) -> Actor:
    """The participant behind the session. Derived only from the server-side session."""
    return resolve_session(conn, token)


def project_actor(project_id: str, actor: Actor = Depends(current_actor)) -> Actor:
    """The actor, if they belong to the project in the URL.

    Other projects answer 404 (not 403) so their existence is not revealed.
    """
    if actor.project_id != project_id:
        raise NotFoundError("Project not found.", code="PROJECT_NOT_FOUND")
    return actor


def expected_revision(if_match: Annotated[str | None, Header(alias="If-Match")] = None) -> int:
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


def get_paypal_client(request: Request):
    """PayPal client for gateway-authorized operations. 503 PAYPAL_NOT_CONFIGURED if credentials are missing.

    Tests override this dependency with a client that uses a mocked HTTP transport.
    """
    from app.gateway.executor import client_for

    return client_for(request.app.state, request.app.state.settings)


def get_optional_paypal_client(request: Request):
    """The PayPal client, or None when PayPal is not configured."""
    from app.gateway.executor import PayPalUnavailableError, client_for

    try:
        return client_for(request.app.state, request.app.state.settings)
    except PayPalUnavailableError:
        return None


def get_braintree_client(request: Request):
    """Braintree Sandbox client for gateway-authorized payments. 503 BRAINTREE_NOT_CONFIGURED if keys are missing.

    Tests install a fake client on app.state instead.
    """
    from app.gateway.braintree_executor import client_for

    return client_for(request.app.state, request.app.state.settings)


def get_provider_factory(request: Request):
    """Return a zero-argument callable that builds the configured LLM provider.

    Tests override this dependency to inject a mocked provider.
    """
    settings: Settings = request.app.state.settings

    def factory() -> LLMProvider:
        return build_provider(settings)

    return factory
