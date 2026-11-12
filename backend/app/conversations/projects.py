"""Project (workspace) persistence.

Creating a project creates its two participants (freelancer and client) and
returns one access key for each. See app/identity/service.py for how keys and
sessions work and what their limitations are.
"""

import sqlite3

from app.api.schemas.projects import ParticipantOut, ProjectCreate, ProjectCreated, ProjectOut
from app.db import transaction
from app.db.helpers import new_id, now_iso
from app.errors import NotFoundError
from app.identity.service import create_participants, participants_of

_SELECT = """
SELECT p.*,
       EXISTS (SELECT 1 FROM agreement_drafts d WHERE d.project_id = p.id) AS has_draft,
       (SELECT COUNT(*) FROM messages m WHERE m.project_id = p.id) AS message_count
FROM projects p
"""

KEY_NOTICE = (
    "These access keys are shown only once. Keep the freelancer key yourself and give the client key "
    "only to the client. Anyone holding a key can act as that participant in this demo."
)


def _row_to_out(conn: sqlite3.Connection, row: sqlite3.Row) -> ProjectOut:
    return ProjectOut(
        id=row["id"],
        title=row["title"],
        description=row["description"],
        freelancer_name=row["freelancer_name"],
        client_name=row["client_name"],
        participants=[
            ParticipantOut(
                id=p["id"], role=p["role"], display_name=p["display_name"], can_sign_in=bool(p["can_sign_in"]),
                billing_email=p["billing_email"],
            )
            for p in participants_of(conn, row["id"])
        ],
        has_draft=bool(row["has_draft"]),
        message_count=row["message_count"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def create_project(conn: sqlite3.Connection, data: ProjectCreate) -> ProjectCreated:
    project_id, ts = new_id(), now_iso()
    with transaction(conn):
        conn.execute(
            "INSERT INTO projects (id, title, description, freelancer_name, client_name, created_at, updated_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (project_id, data.title, data.description, data.freelancer_name, data.client_name, ts, ts),
        )
        keys = create_participants(conn, project_id, {"freelancer": data.freelancer_name, "client": data.client_name})
    return ProjectCreated(project=get_project(conn, project_id), access_keys=keys, notice=KEY_NOTICE)


def get_project(conn: sqlite3.Connection, project_id: str) -> ProjectOut:
    row = conn.execute(_SELECT + " WHERE p.id = ?", (project_id,)).fetchone()
    if row is None:
        raise NotFoundError("Project not found.", code="PROJECT_NOT_FOUND")
    return _row_to_out(conn, row)


def ensure_project_exists(conn: sqlite3.Connection, project_id: str) -> None:
    if conn.execute("SELECT 1 FROM projects WHERE id = ?", (project_id,)).fetchone() is None:
        raise NotFoundError("Project not found.", code="PROJECT_NOT_FOUND")


def touch_project(conn: sqlite3.Connection, project_id: str) -> None:
    conn.execute("UPDATE projects SET updated_at = ? WHERE id = ?", (now_iso(), project_id))
