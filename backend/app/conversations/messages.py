"""Persistent project conversation."""

import sqlite3
from typing import Literal

from app.api.schemas.messages import MessageOut
from app.conversations.projects import ensure_project_exists, touch_project
from app.db import transaction
from app.db.helpers import now_iso
from app.errors import InvalidInputError

Role = Literal["freelancer", "client", "assistant"]
MAX_CONTENT = 4000


def _row_to_out(row: sqlite3.Row) -> MessageOut:
    return MessageOut(
        id=row["id"], project_id=row["project_id"], role=row["role"], content=row["content"], created_at=row["created_at"]
    )


def add_message(conn: sqlite3.Connection, project_id: str, role: Role, content: str) -> MessageOut:
    text = content.strip()
    if not text:
        raise InvalidInputError("Message cannot be empty.", fields=[{"field": "content", "message": "Message cannot be empty."}])
    if len(text) > MAX_CONTENT:
        raise InvalidInputError(f"Message must be at most {MAX_CONTENT} characters.")
    ensure_project_exists(conn, project_id)
    with transaction(conn):
        cur = conn.execute(
            "INSERT INTO messages (project_id, role, content, created_at) VALUES (?, ?, ?, ?)",
            (project_id, role, text, now_iso()),
        )
        touch_project(conn, project_id)
    row = conn.execute("SELECT * FROM messages WHERE id = ?", (cur.lastrowid,)).fetchone()
    return _row_to_out(row)


def list_messages(conn: sqlite3.Connection, project_id: str) -> list[MessageOut]:
    """All messages for a project, oldest first."""
    ensure_project_exists(conn, project_id)
    rows = conn.execute("SELECT * FROM messages WHERE project_id = ? ORDER BY id", (project_id,)).fetchall()
    return [_row_to_out(r) for r in rows]
