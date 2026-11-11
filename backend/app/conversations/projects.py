"""Project (workspace) persistence.

Prototype assumption: there is no authentication. A project records the
freelancer's and client's display names only; they are not verified identities.
"""

import sqlite3

from app.api.schemas.projects import ProjectCreate, ProjectOut
from app.db import transaction
from app.db.helpers import new_id, now_iso
from app.errors import NotFoundError

_SELECT = """
SELECT p.*,
       EXISTS (SELECT 1 FROM agreement_drafts d WHERE d.project_id = p.id) AS has_draft,
       (SELECT COUNT(*) FROM messages m WHERE m.project_id = p.id) AS message_count
FROM projects p
"""


def _row_to_out(row: sqlite3.Row) -> ProjectOut:
    return ProjectOut(
        id=row["id"],
        title=row["title"],
        description=row["description"],
        freelancer_name=row["freelancer_name"],
        client_name=row["client_name"],
        has_draft=bool(row["has_draft"]),
        message_count=row["message_count"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def create_project(conn: sqlite3.Connection, data: ProjectCreate) -> ProjectOut:
    project_id, ts = new_id(), now_iso()
    with transaction(conn):
        conn.execute(
            "INSERT INTO projects (id, title, description, freelancer_name, client_name, created_at, updated_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (project_id, data.title, data.description, data.freelancer_name, data.client_name, ts, ts),
        )
    return get_project(conn, project_id)


def list_projects(conn: sqlite3.Connection) -> list[ProjectOut]:
    rows = conn.execute(_SELECT + " ORDER BY p.created_at DESC, p.id").fetchall()
    return [_row_to_out(r) for r in rows]


def get_project(conn: sqlite3.Connection, project_id: str) -> ProjectOut:
    row = conn.execute(_SELECT + " WHERE p.id = ?", (project_id,)).fetchone()
    if row is None:
        raise NotFoundError("Project not found.", code="PROJECT_NOT_FOUND")
    return _row_to_out(row)


def ensure_project_exists(conn: sqlite3.Connection, project_id: str) -> None:
    if conn.execute("SELECT 1 FROM projects WHERE id = ?", (project_id,)).fetchone() is None:
        raise NotFoundError("Project not found.", code="PROJECT_NOT_FOUND")


def touch_project(conn: sqlite3.Connection, project_id: str) -> None:
    conn.execute("UPDATE projects SET updated_at = ? WHERE id = ?", (now_iso(), project_id))
