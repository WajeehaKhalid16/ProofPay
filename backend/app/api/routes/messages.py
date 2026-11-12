import sqlite3

from fastapi import APIRouter, Depends, Query, status

from app.api.deps import get_db, project_actor
from app.api.schemas.messages import MessageCreate, MessageList, MessageOut
from app.conversations import messages as service
from app.identity.service import Actor, ForbiddenError

router = APIRouter(prefix="/projects/{project_id}/messages", tags=["conversation"])


@router.get("", response_model=MessageList)
def list_messages(
    project_id: str,
    limit: int | None = Query(default=None, ge=1, le=service.MAX_PAGE),
    before: int | None = Query(default=None, ge=1),
    actor: Actor = Depends(project_actor),
    conn: sqlite3.Connection = Depends(get_db),
) -> MessageList:
    """Oldest first. Without `limit`, the whole conversation; with `limit`, the
    newest page (older than `before`), and `has_more` tells if older ones exist."""
    messages = service.list_messages(conn, project_id, limit=limit, before_id=before)
    more = limit is not None and service.has_older(conn, project_id, messages[0].id if messages else None)
    return MessageList(messages=messages, has_more=more)


@router.post("", response_model=MessageOut, status_code=status.HTTP_201_CREATED)
def add_message(
    project_id: str,
    body: MessageCreate,
    actor: Actor = Depends(project_actor),
    conn: sqlite3.Connection = Depends(get_db),
) -> MessageOut:
    if body.role is not None and body.role != actor.role:
        raise ForbiddenError(
            f"You are signed in as the {actor.role}; you cannot post as the {body.role}.", code="ROLE_MISMATCH"
        )
    return service.add_message(conn, project_id, actor.role, body.content, participant_id=actor.participant_id)
