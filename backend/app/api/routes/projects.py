import sqlite3

from fastapi import APIRouter, Depends, Request, Response, status

from app.errors import AppError

from app.api.deps import bearer_token, current_actor, get_db, get_settings_dep, project_actor
from app.api.schemas.projects import (
    ParticipantOut,
    ProjectCreate,
    ProjectCreated,
    ProjectList,
    ProjectOut,
    SessionOut,
    SignInOut,
    SignInRequest,
)
from app.api.schemas.payments import BillingEmailUpdate
from app.config import Settings
from app.conversations import projects as service
from app.identity import service as identity
from app.identity.service import Actor

router = APIRouter(tags=["projects and sessions"])


def _session_out(conn: sqlite3.Connection, actor: Actor) -> dict:
    project = service.get_project(conn, actor.project_id)
    participant = next(p for p in project.participants if p.id == actor.participant_id)
    return {"participant": participant, "project_id": project.id, "project_title": project.title}


@router.post("/projects", response_model=ProjectCreated, status_code=status.HTTP_201_CREATED)
def create_project(body: ProjectCreate, conn: sqlite3.Connection = Depends(get_db)) -> ProjectCreated:
    """Create a workspace with its freelancer and client. Returns both access keys once."""
    return service.create_project(conn, body)


@router.get("/projects", response_model=ProjectList)
def list_projects(actor: Actor = Depends(current_actor), conn: sqlite3.Connection = Depends(get_db)) -> ProjectList:
    """Projects visible to this session (a session belongs to exactly one project)."""
    return ProjectList(projects=[service.get_project(conn, actor.project_id)])


@router.get("/projects/{project_id}", response_model=ProjectOut)
def get_project(project_id: str, actor: Actor = Depends(project_actor), conn: sqlite3.Connection = Depends(get_db)) -> ProjectOut:
    return service.get_project(conn, project_id)


@router.post("/sessions", response_model=SignInOut, status_code=status.HTTP_201_CREATED)
def sign_in(
    body: SignInRequest, request: Request, conn: sqlite3.Connection = Depends(get_db),
    settings: Settings = Depends(get_settings_dep),
) -> SignInOut:
    """Exchange an access key for a session token (demo authentication).

    Repeated failures from one address are refused for a while (429).
    """
    limiter = request.app.state.signin_limiter
    who = request.client.host if request.client else "unknown"
    if limiter.blocked(who):
        raise TooManyAttempts("Too many failed sign-in attempts. Wait a few minutes and try again.")
    try:
        token, expires, actor = identity.sign_in(conn, body.access_key, settings.session_ttl_hours)
    except identity.AuthError:
        limiter.record_failure(who)
        raise
    limiter.reset(who)
    return SignInOut(token=token, expires_at=expires, **_session_out(conn, actor))


class TooManyAttempts(AppError):
    status_code = 429
    code = "TOO_MANY_ATTEMPTS"


@router.get("/session", response_model=SessionOut)
def current_session(actor: Actor = Depends(current_actor), conn: sqlite3.Connection = Depends(get_db)) -> SessionOut:
    return SessionOut(**_session_out(conn, actor))


@router.put("/session/billing-email", response_model=SessionOut)
def set_billing_email(
    body: BillingEmailUpdate, actor: Actor = Depends(current_actor), conn: sqlite3.Connection = Depends(get_db)
) -> SessionOut:
    """Set (or clear) the signed-in participant's own invoice email.

    Only the participant can change their own email. It takes effect for
    invoicing only after it is frozen into a new version and both parties approve.
    """
    identity.set_billing_email(conn, actor, body.billing_email)
    return SessionOut(**_session_out(conn, actor))


@router.delete("/session", status_code=status.HTTP_204_NO_CONTENT)
def sign_out(token: str = Depends(bearer_token), conn: sqlite3.Connection = Depends(get_db)) -> Response:
    identity.revoke_session(conn, token)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


__all__ = ["router", "ParticipantOut"]
