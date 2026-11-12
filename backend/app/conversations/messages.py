"""Persistent project conversation.

Human messages are posted by a signed-in participant; the role and author come
from the session. Assistant messages are written only by the backend and carry
no participant, so they can never stand in for a person or an approval.
"""

import sqlite3
from typing import Literal

from app.api.schemas.messages import MessageOut
from app.conversations.projects import ensure_project_exists, touch_project
from app.db import transaction
from app.db.helpers import now_iso
from app.errors import InvalidInputError

Role = Literal["freelancer", "client", "assistant"]
MAX_CONTENT = 4000
MAX_PAGE = 200

_SELECT = """
SELECT m.*, p.display_name AS author_name
FROM messages m LEFT JOIN participants p ON p.id = m.participant_id
"""


def _row_to_out(row: sqlite3.Row) -> MessageOut:
    return MessageOut(
        id=row["id"],
        project_id=row["project_id"],
        role=row["role"],
        participant_id=row["participant_id"],
        author_name=row["author_name"],
        content=row["content"],
        created_at=row["created_at"],
    )


def add_message(
    conn: sqlite3.Connection, project_id: str, role: Role, content: str, participant_id: str | None = None
) -> MessageOut:
    if role != "assistant" and participant_id is None:
        raise InvalidInputError("Human messages need a signed-in participant.")
    if role == "assistant" and participant_id is not None:
        raise InvalidInputError("Assistant messages cannot belong to a participant.")
    text = content.strip()
    if not text:
        raise InvalidInputError("Message cannot be empty.", fields=[{"field": "content", "message": "Message cannot be empty."}])
    if len(text) > MAX_CONTENT:
        raise InvalidInputError(f"Message must be at most {MAX_CONTENT} characters.")
    ensure_project_exists(conn, project_id)
    with transaction(conn):
        cur = conn.execute(
            "INSERT INTO messages (project_id, role, participant_id, content, created_at) VALUES (?, ?, ?, ?, ?)",
            (project_id, role, participant_id, text, now_iso()),
        )
        touch_project(conn, project_id)
    row = conn.execute(_SELECT + " WHERE m.id = ?", (cur.lastrowid,)).fetchone()
    return _row_to_out(row)


def list_messages(
    conn: sqlite3.Connection, project_id: str, *, limit: int | None = None, before_id: int | None = None
) -> list[MessageOut]:
    """Messages oldest first. With `limit`, returns the newest `limit` messages
    (older than `before_id` if given), still in chronological order."""
    ensure_project_exists(conn, project_id)
    if limit is None:
        rows = conn.execute(_SELECT + " WHERE m.project_id = ? ORDER BY m.id", (project_id,)).fetchall()
        return [_row_to_out(r) for r in rows]
    params: list = [project_id]
    where = " WHERE m.project_id = ?"
    if before_id is not None:
        where += " AND m.id < ?"
        params.append(before_id)
    rows = conn.execute(_SELECT + where + " ORDER BY m.id DESC LIMIT ?", (*params, limit)).fetchall()
    return [_row_to_out(r) for r in reversed(rows)]


def has_older(conn: sqlite3.Connection, project_id: str, first_id: int | None) -> bool:
    if first_id is None:
        return False
    return conn.execute("SELECT EXISTS (SELECT 1 FROM messages WHERE project_id = ? AND id < ?)", (project_id, first_id)).fetchone()[0] == 1
