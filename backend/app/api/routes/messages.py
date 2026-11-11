import sqlite3

from fastapi import APIRouter, Depends, status

from app.api.deps import get_db
from app.api.schemas.messages import MessageCreate, MessageList, MessageOut
from app.conversations import messages as service

router = APIRouter(prefix="/projects/{project_id}/messages", tags=["conversation"])


@router.get("", response_model=MessageList)
def list_messages(project_id: str, conn: sqlite3.Connection = Depends(get_db)) -> MessageList:
    return MessageList(messages=service.list_messages(conn, project_id))


@router.post("", response_model=MessageOut, status_code=status.HTTP_201_CREATED)
def add_message(project_id: str, body: MessageCreate, conn: sqlite3.Connection = Depends(get_db)) -> MessageOut:
    return service.add_message(conn, project_id, body.role, body.content)
