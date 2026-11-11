"""Server-side provenance for agreement draft values.

Each non-empty draft value has one source:
- manual:      typed or changed through the API without matching a stored AI
               proposal. ("Manual" does not identify who; there is no auth.)
- ai_proposed: equal to the value in a stored AI proposal the client said it
               loaded, and not changed since. Not yet reviewed.
- ai_reviewed: was ai_proposed and a person marked it reviewed. This is NOT
               approval of the agreement.

The client can only name a proposal id. The server loads that stored proposal
and compares values itself; it never accepts provenance labels from the client.
A client that omits the proposal id causes AI text to be labelled manual; that
cannot be prevented without authentication and is documented as a limitation.
"""

import json
import sqlite3
from decimal import Decimal

from app.db.helpers import now_iso
from app.errors import InvalidInputError

SCALAR_FIELDS = ("title", "scope", "deliverables", "currency", "total_amount", "revision_allowance", "additional_terms")
MILESTONE_FIELDS = ("name", "description", "amount")
AMOUNT_FIELDS = {"total_amount", "amount"}

Prov = tuple[str, str | None]  # (source, proposal_id)


def milestone_key(milestone_id: str, field: str) -> str:
    return f"milestones.{milestone_id}.{field}"


def is_empty(value) -> bool:
    if value is None:
        return True
    if isinstance(value, str):
        return not value.strip()
    if isinstance(value, list):
        return not value
    return False


def same_value(field: str, a, b) -> bool:
    """Compare two values of one field, exactly (amounts as Decimal)."""
    if is_empty(a) or is_empty(b):
        return is_empty(a) and is_empty(b)
    if field in AMOUNT_FIELDS:
        return Decimal(str(a)) == Decimal(str(b))
    if field == "deliverables":
        return [str(x).strip() for x in a] == [str(x).strip() for x in b]
    if isinstance(a, str) and isinstance(b, str):
        return a.strip() == b.strip()
    return a == b


def load(conn: sqlite3.Connection, project_id: str) -> dict[str, Prov]:
    rows = conn.execute(
        "SELECT field_key, source, proposal_id FROM draft_field_provenance WHERE project_id = ?", (project_id,)
    ).fetchall()
    return {r["field_key"]: (r["source"], r["proposal_id"]) for r in rows}


def replace_all(conn: sqlite3.Connection, project_id: str, provenance: dict[str, Prov]) -> None:
    conn.execute("DELETE FROM draft_field_provenance WHERE project_id = ?", (project_id,))
    ts = now_iso()
    for key, (source, proposal_id) in provenance.items():
        conn.execute(
            "INSERT INTO draft_field_provenance (project_id, field_key, source, proposal_id, updated_at)"
            " VALUES (?, ?, ?, ?, ?)",
            (project_id, key, source, proposal_id, ts),
        )


def set_manual(conn: sqlite3.Connection, project_id: str, key: str, value) -> None:
    """Record a human change to one value (or forget provenance if now empty)."""
    if is_empty(value):
        conn.execute("DELETE FROM draft_field_provenance WHERE project_id = ? AND field_key = ?", (project_id, key))
        return
    conn.execute(
        "INSERT INTO draft_field_provenance (project_id, field_key, source, proposal_id, updated_at)"
        " VALUES (?, ?, 'manual', NULL, ?)"
        " ON CONFLICT (project_id, field_key) DO UPDATE SET source = 'manual', proposal_id = NULL,"
        " updated_at = excluded.updated_at",
        (project_id, key, now_iso()),
    )


def forget_milestone(conn: sqlite3.Connection, project_id: str, milestone_id: str) -> None:
    for field in MILESTONE_FIELDS:
        conn.execute(
            "DELETE FROM draft_field_provenance WHERE project_id = ? AND field_key = ?",
            (project_id, milestone_key(milestone_id, field)),
        )


def mark_reviewed(conn: sqlite3.Connection, project_id: str) -> int:
    cur = conn.execute(
        "UPDATE draft_field_provenance SET source = 'ai_reviewed', updated_at = ?"
        " WHERE project_id = ? AND source = 'ai_proposed'",
        (now_iso(), project_id),
    )
    return cur.rowcount


def has_ai_values(conn: sqlite3.Connection, project_id: str) -> bool:
    row = conn.execute(
        "SELECT EXISTS (SELECT 1 FROM draft_field_provenance WHERE project_id = ? AND source != 'manual')",
        (project_id,),
    ).fetchone()
    return bool(row[0])


def load_proposal(conn: sqlite3.Connection, project_id: str, proposal_id: str) -> dict:
    row = conn.execute(
        "SELECT proposal_json FROM ai_proposals WHERE id = ? AND project_id = ?", (proposal_id, project_id)
    ).fetchone()
    if row is None:
        raise InvalidInputError(
            "Unknown AI proposal for this project.",
            fields=[{"field": "source_proposal_id", "message": "Unknown AI proposal for this project."}],
        )
    return json.loads(row["proposal_json"])


def decide(
    field: str,
    new_value,
    *,
    key: str,
    previous: dict[str, Prov],
    previous_value=None,
    has_previous: bool,
    proposal_values: list,
    proposal_id: str | None,
) -> Prov | None:
    """Provenance for one saved value.

    1. Empty value: no provenance.
    2. Unchanged since the last save: keep its existing provenance.
    3. Changed and equal to the loaded stored proposal: ai_proposed.
    4. Otherwise: manual.
    """
    if is_empty(new_value):
        return None
    if has_previous and key in previous and same_value(field, new_value, previous_value):
        return previous[key]
    if proposal_id and any(same_value(field, new_value, pv) for pv in proposal_values if not is_empty(pv)):
        return ("ai_proposed", proposal_id)
    return ("manual", None)
