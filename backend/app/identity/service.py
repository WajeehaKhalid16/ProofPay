"""Demo identities and server-side sessions (Phase 3).

How it works (prototype, not production authentication):
- Creating a project creates two participants: one freelancer, one client.
- Each participant gets a random access key (shown once at project creation).
  Only its SHA-256 hash is stored.
- Exchanging an access key for a session returns a random bearer token. Only
  the token's SHA-256 hash is stored, with an expiry. Requests send
  `Authorization: Bearer <token>`.
- Every project-scoped action derives the actor (participant, project, role)
  from the session on the server. Roles or user ids sent by the browser are
  never trusted.

Limitations: whoever holds an access key acts as that participant. In this demo
the person who creates a project sees both keys and is trusted to hand the
client key to the client. There are no passwords, no account recovery and no
rate limiting.

Keys and tokens are 32 bytes of randomness, so a single SHA-256 (not a slow
password hash) is appropriate: they cannot be guessed or brute-forced offline.
"""

import hashlib
import secrets
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal

from app.db import transaction
from app.db.helpers import new_id, now_iso
from app.errors import AppError, NotFoundError

Role = Literal["freelancer", "client"]
ROLES: tuple[Role, Role] = ("freelancer", "client")


class AuthError(AppError):
    status_code = 401
    code = "AUTH_REQUIRED"


class ForbiddenError(AppError):
    status_code = 403
    code = "FORBIDDEN"


@dataclass(frozen=True)
class Actor:
    participant_id: str
    project_id: str
    role: Role
    display_name: str


def _hash(secret: str) -> str:
    return hashlib.sha256(secret.encode("utf-8")).hexdigest()


def new_access_key() -> str:
    return "ppk_" + secrets.token_urlsafe(32)


def new_session_token() -> str:
    return "pps_" + secrets.token_urlsafe(32)


def create_participants(conn: sqlite3.Connection, project_id: str, names: dict[Role, str]) -> dict[Role, str]:
    """Inside a transaction: create both participants and return their access keys."""
    keys: dict[Role, str] = {}
    ts = now_iso()
    for role in ROLES:
        key = new_access_key()
        conn.execute(
            "INSERT INTO participants (id, project_id, role, display_name, access_key_hash, access_key_issued_at, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (new_id(), project_id, role, names[role], _hash(key), ts, ts),
        )
        keys[role] = key
    return keys


def issue_access_keys(conn: sqlite3.Connection, project_id: str) -> dict[Role, str]:
    """Rotate both access keys of a project and revoke its open sessions.

    Used by the local CLI for projects created before Phase 3. Not exposed over HTTP.
    """
    keys: dict[Role, str] = {}
    with transaction(conn):
        rows = conn.execute("SELECT id, role FROM participants WHERE project_id = ?", (project_id,)).fetchall()
        if len(rows) != 2:
            raise NotFoundError("Project not found or has no participants.", code="PROJECT_NOT_FOUND")
        ts = now_iso()
        for row in rows:
            key = new_access_key()
            conn.execute(
                "UPDATE participants SET access_key_hash = ?, access_key_issued_at = ? WHERE id = ?",
                (_hash(key), ts, row["id"]),
            )
            conn.execute(
                "UPDATE sessions SET revoked_at = ? WHERE participant_id = ? AND revoked_at IS NULL", (ts, row["id"])
            )
            keys[row["role"]] = key
    return keys


def sign_in(conn: sqlite3.Connection, access_key: str, ttl_hours: float) -> tuple[str, str, Actor]:
    """Exchange an access key for a new session. Returns (token, expires_at, actor)."""
    row = conn.execute(
        "SELECT id, project_id, role, display_name FROM participants WHERE access_key_hash = ?", (_hash(access_key),)
    ).fetchone()
    if row is None:
        raise AuthError("That access key is not valid.", code="INVALID_ACCESS_KEY")
    token = new_session_token()
    now = datetime.now(UTC)
    expires = (now + timedelta(hours=ttl_hours)).isoformat(timespec="seconds").replace("+00:00", "Z")
    with transaction(conn):
        conn.execute(
            "INSERT INTO sessions (token_hash, participant_id, created_at, expires_at) VALUES (?, ?, ?, ?)",
            (_hash(token), row["id"], now_iso(), expires),
        )
    return token, expires, Actor(row["id"], row["project_id"], row["role"], row["display_name"])


def resolve_session(conn: sqlite3.Connection, token: str) -> Actor:
    row = conn.execute(
        """SELECT p.id, p.project_id, p.role, p.display_name, s.expires_at, s.revoked_at
           FROM sessions s JOIN participants p ON p.id = s.participant_id
           WHERE s.token_hash = ?""",
        (_hash(token),),
    ).fetchone()
    if row is None or row["revoked_at"] is not None:
        raise AuthError("Your session is not valid. Sign in again with your access key.", code="SESSION_INVALID")
    if row["expires_at"] <= datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z"):
        raise AuthError("Your session has expired. Sign in again with your access key.", code="SESSION_EXPIRED")
    return Actor(row["id"], row["project_id"], row["role"], row["display_name"])


def revoke_session(conn: sqlite3.Connection, token: str) -> None:
    with transaction(conn):
        conn.execute("UPDATE sessions SET revoked_at = ? WHERE token_hash = ? AND revoked_at IS NULL", (now_iso(), _hash(token)))


def set_billing_email(conn: sqlite3.Connection, actor: Actor, email: str | None) -> None:
    """A participant sets their own invoice email (never someone else's)."""
    with transaction(conn):
        conn.execute(
            "UPDATE participants SET billing_email = ? WHERE id = ?",
            (email.strip().lower() if email else None, actor.participant_id),
        )


def participants_of(conn: sqlite3.Connection, project_id: str) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT id, role, display_name, billing_email, access_key_hash IS NOT NULL AS can_sign_in FROM participants"
        " WHERE project_id = ? ORDER BY role DESC",
        (project_id,),
    ).fetchall()
