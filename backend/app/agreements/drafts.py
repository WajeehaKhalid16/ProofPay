"""Editable agreement drafts and their milestones.

A draft is working material. It is always status 'draft', can always be edited,
and carries no payment authority. Approval and frozen versions are a later phase.

Concurrency: every write names the revision it was based on (If-Match). The
check, all validation, every change and the revision increment happen inside
one BEGIN IMMEDIATE transaction, so a stale write is rejected (409) and a
failed write changes nothing, including the revision.

Input is validated strictly (bad currency codes, non-positive amounts, too many
decimal places, non-ASCII digits are rejected with 422). Completeness and
consistency problems do not block saving but are always reported in the
response's `validation` block.
"""

import json
import sqlite3
from decimal import Decimal

from app.agreements import provenance as prov
from app.agreements.validation import (
    MilestoneTerms,
    MoneyError,
    Terms,
    check_terms,
    format_amount,
    normalize_currency,
    parse_amount,
    sum_amounts,
)
from app.agreements.validation.money import MAX_AMOUNT
from app.api.schemas.common import IssueOut, ValidationSummary
from app.api.schemas.drafts import (
    DraftIn,
    DraftOut,
    MilestoneCreate,
    MilestoneIn,
    MilestoneOut,
    MilestoneUpdate,
    ProvenanceOut,
)
from app.conversations.projects import ensure_project_exists, touch_project
from app.db import read_snapshot, transaction
from app.db.helpers import new_id, now_iso
from app.errors import ConflictError, InvalidInputError, NotFoundError

MAX_MILESTONES = 50


# ---------------------------------------------------------------- validation


class _Errors:
    def __init__(self) -> None:
        self.fields: list[dict] = []

    def add(self, field: str, message: str) -> None:
        self.fields.append({"field": field, "message": message})

    def raise_if_any(self) -> None:
        if self.fields:
            raise InvalidInputError("Some agreement terms are invalid.", fields=self.fields)


def _currency(raw: str | None, errors: _Errors, field: str = "currency") -> str | None:
    try:
        return normalize_currency(raw)
    except MoneyError as exc:
        errors.add(field, str(exc))
        return None


def _amount(raw: str | None, currency: str | None, errors: _Errors, field: str) -> Decimal | None:
    try:
        return parse_amount(raw, currency)
    except MoneyError as exc:
        errors.add(field, str(exc))
        return None


def _check_milestone_currency(raw: str | None, draft_currency: str | None, errors: _Errors, field: str) -> None:
    if raw is None or not raw.strip():
        return
    code = _currency(raw, errors, field)
    if code is not None and code != draft_currency:
        errors.add(field, f"Milestone currency {code} does not match the agreement currency {draft_currency or '(not set)'}.")


# ---------------------------------------------------------------- reading


def _milestone_rows(conn: sqlite3.Connection, project_id: str) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT * FROM agreement_milestones WHERE project_id = ? ORDER BY position, created_at", (project_id,)
    ).fetchall()


def get_draft(conn: sqlite3.Connection, project_id: str) -> DraftOut:
    with read_snapshot(conn):
        ensure_project_exists(conn, project_id)
        row = conn.execute("SELECT * FROM agreement_drafts WHERE project_id = ?", (project_id,)).fetchone()
        if row is None:
            raise NotFoundError("This project has no agreement draft yet.", code="DRAFT_NOT_FOUND")
        milestones = _milestone_rows(conn, project_id)
        provenance = prov.load(conn, project_id)

    currency = row["currency"]
    total = Decimal(row["total_amount"]) if row["total_amount"] is not None else None
    amounts = [Decimal(m["amount"]) if m["amount"] is not None else None for m in milestones]
    deliverables = json.loads(row["deliverables_json"])

    known = [a for a in amounts if a is not None]
    milestone_sum = sum_amounts(known) if milestones and len(known) == len(amounts) else None

    issues = check_terms(
        Terms(
            title=row["title"],
            scope=row["scope"],
            deliverables=deliverables,
            currency=currency,
            total_amount=total,
            milestones=[MilestoneTerms(name=m["name"], amount=a) for m, a in zip(milestones, amounts)],
        )
    )

    return DraftOut(
        project_id=project_id,
        status=row["status"],
        revision=row["revision"],
        origin=row["origin"],
        title=row["title"],
        scope=row["scope"],
        deliverables=deliverables,
        currency=currency,
        total_amount=format_amount(total, currency),
        revision_allowance=row["revision_allowance"],
        additional_terms=row["additional_terms"],
        milestones=[
            MilestoneOut(
                id=m["id"],
                position=m["position"],
                name=m["name"],
                description=m["description"],
                amount=format_amount(a, currency),
                currency=currency,
            )
            for m, a in zip(milestones, amounts)
        ],
        milestone_sum=format_amount(milestone_sum, currency),
        provenance={k: ProvenanceOut(source=s, proposal_id=p) for k, (s, p) in provenance.items()},
        validation=ValidationSummary(is_complete=not issues, issues=[IssueOut(**i.as_dict()) for i in issues]),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


# ---------------------------------------------------------------- write helpers


def _claim(conn: sqlite3.Connection, project_id: str, expected_revision: int) -> sqlite3.Row:
    """Inside a write transaction: load the draft and check the client's revision."""
    row = conn.execute("SELECT * FROM agreement_drafts WHERE project_id = ?", (project_id,)).fetchone()
    if row is None:
        ensure_project_exists(conn, project_id)
        raise NotFoundError("This project has no agreement draft yet.", code="DRAFT_NOT_FOUND")
    if row["revision"] != expected_revision:
        raise ConflictError(
            f"The draft changed since you loaded it (you edited revision {expected_revision}; the current revision "
            f"is {row['revision']}). Nothing was saved. Reload the latest version before editing.",
            code="REVISION_CONFLICT",
        )
    return row


def _finish(conn: sqlite3.Connection, project_id: str, *, bump: bool = True) -> None:
    """Derive origin from stored provenance, bump the revision, touch the project."""
    origin = "ai_assisted" if prov.has_ai_values(conn, project_id) else "manual"
    conn.execute(
        "UPDATE agreement_drafts SET origin = ?, revision = revision + ?, updated_at = ? WHERE project_id = ?",
        (origin, 1 if bump else 0, now_iso(), project_id),
    )
    touch_project(conn, project_id)


def _renumber(conn: sqlite3.Connection, ordered_ids: list[str]) -> None:
    for position, mid in enumerate(ordered_ids):
        conn.execute("UPDATE agreement_milestones SET position = ? WHERE id = ?", (position, mid))


def _load_milestone(conn: sqlite3.Connection, project_id: str, milestone_id: str) -> sqlite3.Row:
    m = conn.execute(
        "SELECT * FROM agreement_milestones WHERE id = ? AND project_id = ?", (milestone_id, project_id)
    ).fetchone()
    if m is None:
        raise NotFoundError("Milestone not found in this draft.", code="MILESTONE_NOT_FOUND")
    return m


# ---------------------------------------------------------------- full content


def _write_content(
    conn: sqlite3.Connection,
    project_id: str,
    data: DraftIn,
    *,
    previous_row: sqlite3.Row | None,
) -> None:
    """Validate and store full draft content plus server-derived provenance.

    Must run inside a write transaction.
    """
    errors = _Errors()
    currency = _currency(data.currency, errors)
    total = _amount(data.total_amount, currency, errors, "total_amount")

    previous_milestones = {m["id"]: m for m in _milestone_rows(conn, project_id)} if previous_row else {}
    parsed: list[tuple[MilestoneIn, Decimal | None]] = []
    seen: set[str] = set()
    for i, m in enumerate(data.milestones):
        if m.id is not None:
            if m.id not in previous_milestones:
                errors.add(f"milestones.{i}.id", "Unknown milestone id for this draft.")
            elif m.id in seen:
                errors.add(f"milestones.{i}.id", "Milestone listed twice.")
            seen.add(m.id)
        _check_milestone_currency(m.currency, currency, errors, f"milestones.{i}.currency")
        parsed.append((m, _amount(m.amount, currency, errors, f"milestones.{i}.amount")))

    proposal = None
    if data.source_proposal_id:
        try:
            proposal = prov.load_proposal(conn, project_id, data.source_proposal_id)
        except InvalidInputError as exc:
            errors.fields.extend(exc.fields)
    errors.raise_if_any()

    # ---- provenance (decided before anything is overwritten)
    previous = prov.load(conn, project_id)
    proposal_id = data.source_proposal_id if proposal else None
    new_prov: dict[str, prov.Prov] = {}
    new_scalars = {
        "title": data.title,
        "scope": data.scope,
        "deliverables": data.deliverables,
        "currency": currency,
        "total_amount": format_amount(total, currency),
        "revision_allowance": data.revision_allowance,
        "additional_terms": data.additional_terms,
    }
    previous_scalars = (
        {
            "title": previous_row["title"],
            "scope": previous_row["scope"],
            "deliverables": json.loads(previous_row["deliverables_json"]),
            "currency": previous_row["currency"],
            "total_amount": previous_row["total_amount"],
            "revision_allowance": previous_row["revision_allowance"],
            "additional_terms": previous_row["additional_terms"],
        }
        if previous_row
        else {}
    )
    for field, value in new_scalars.items():
        decided = prov.decide(
            field,
            value,
            key=field,
            previous=previous,
            previous_value=previous_scalars.get(field),
            has_previous=previous_row is not None,
            proposal_values=[proposal.get(field)] if proposal else [],
            proposal_id=proposal_id,
        )
        if decided:
            new_prov[field] = decided

    # ---- write draft row
    ts = now_iso()
    conn.execute(
        """UPDATE agreement_drafts SET title = ?, scope = ?, deliverables_json = ?, currency = ?,
               total_amount = ?, revision_allowance = ?, additional_terms = ?, updated_at = ?
           WHERE project_id = ?""",
        (
            data.title, data.scope, json.dumps(data.deliverables), currency,
            format_amount(total, currency), data.revision_allowance, data.additional_terms, ts, project_id,
        ),
    )

    # ---- write milestones
    keep = {m.id for m, _ in parsed if m.id}
    for stale in set(previous_milestones) - keep:
        conn.execute("DELETE FROM agreement_milestones WHERE id = ?", (stale,))
    proposal_milestones = proposal.get("milestones", []) if proposal else []
    for position, (m, amount) in enumerate(parsed):
        stored_amount = format_amount(amount, currency)
        if m.id:
            mid = m.id
            conn.execute(
                "UPDATE agreement_milestones SET position = ?, name = ?, description = ?, amount = ?, updated_at = ?"
                " WHERE id = ?",
                (position, m.name, m.description, stored_amount, ts, mid),
            )
        else:
            mid = new_id()
            conn.execute(
                "INSERT INTO agreement_milestones (id, project_id, position, name, description, amount, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (mid, project_id, position, m.name, m.description, stored_amount, ts, ts),
            )
        before = previous_milestones.get(m.id) if m.id else None
        for field, value in (("name", m.name), ("description", m.description), ("amount", stored_amount)):
            key = prov.milestone_key(mid, field)
            decided = prov.decide(
                field,
                value,
                key=key,
                previous=previous,
                previous_value=before[field] if before is not None else None,
                has_previous=before is not None,
                proposal_values=[pm.get(field) for pm in proposal_milestones],
                proposal_id=proposal_id,
            )
            if decided:
                new_prov[key] = decided

    prov.replace_all(conn, project_id, new_prov)


def create_draft(conn: sqlite3.Connection, project_id: str, data: DraftIn | None = None) -> DraftOut:
    """Create the draft at revision 1 (no If-Match: there is nothing to be stale against)."""
    ensure_project_exists(conn, project_id)
    with transaction(conn):
        if conn.execute("SELECT 1 FROM agreement_drafts WHERE project_id = ?", (project_id,)).fetchone():
            raise ConflictError("This project already has an agreement draft.", code="DRAFT_EXISTS")
        ts = now_iso()
        conn.execute(
            "INSERT INTO agreement_drafts (project_id, created_at, updated_at) VALUES (?, ?, ?)", (project_id, ts, ts)
        )
        if data is not None:
            _write_content(conn, project_id, data, previous_row=None)
        _finish(conn, project_id, bump=False)
    return get_draft(conn, project_id)


def replace_draft(conn: sqlite3.Connection, project_id: str, data: DraftIn, expected_revision: int) -> DraftOut:
    with transaction(conn):
        row = _claim(conn, project_id, expected_revision)
        _write_content(conn, project_id, data, previous_row=row)
        _finish(conn, project_id)
    return get_draft(conn, project_id)


# ---------------------------------------------------------------- milestones


def add_milestone(conn: sqlite3.Connection, project_id: str, data: MilestoneCreate, expected_revision: int) -> DraftOut:
    with transaction(conn):
        row = _claim(conn, project_id, expected_revision)
        currency = row["currency"]
        errors = _Errors()
        _check_milestone_currency(data.currency, currency, errors, "currency")
        amount = _amount(data.amount, currency, errors, "amount")
        errors.raise_if_any()

        ids = [m["id"] for m in _milestone_rows(conn, project_id)]
        if len(ids) >= MAX_MILESTONES:
            raise InvalidInputError(f"A draft can have at most {MAX_MILESTONES} milestones.")
        mid, ts = new_id(), now_iso()
        stored_amount = format_amount(amount, currency)
        conn.execute(
            "INSERT INTO agreement_milestones (id, project_id, position, name, description, amount, created_at, updated_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (mid, project_id, len(ids), data.name, data.description, stored_amount, ts, ts),
        )
        position = len(ids) if data.position is None else min(data.position, len(ids))
        ids.insert(position, mid)
        _renumber(conn, ids)
        for field, value in (("name", data.name), ("description", data.description), ("amount", stored_amount)):
            prov.set_manual(conn, project_id, prov.milestone_key(mid, field), value)
        _finish(conn, project_id)
    return get_draft(conn, project_id)


def update_milestone(
    conn: sqlite3.Connection, project_id: str, milestone_id: str, data: MilestoneUpdate, expected_revision: int
) -> DraftOut:
    with transaction(conn):
        row = _claim(conn, project_id, expected_revision)
        current = _load_milestone(conn, project_id, milestone_id)
        currency = row["currency"]  # read inside the transaction: cannot change underneath us
        sent = data.model_fields_set

        errors = _Errors()
        if "name" in sent and data.name is None:
            errors.add("name", "Name cannot be empty.")
        _check_milestone_currency(data.currency, currency, errors, "currency")
        amount = _amount(data.amount, currency, errors, "amount") if "amount" in sent else None
        errors.raise_if_any()

        new_values = {
            "name": data.name if "name" in sent else current["name"],
            "description": data.description if "description" in sent and data.description is not None else current["description"],
            "amount": format_amount(amount, currency) if "amount" in sent else current["amount"],
        }
        conn.execute(
            "UPDATE agreement_milestones SET name = ?, description = ?, amount = ?, updated_at = ? WHERE id = ?",
            (new_values["name"], new_values["description"], new_values["amount"], now_iso(), milestone_id),
        )
        for field, value in new_values.items():
            if not prov.same_value(field, value, current[field]):
                prov.set_manual(conn, project_id, prov.milestone_key(milestone_id, field), value)
        _finish(conn, project_id)
    return get_draft(conn, project_id)


def delete_milestone(conn: sqlite3.Connection, project_id: str, milestone_id: str, expected_revision: int) -> DraftOut:
    with transaction(conn):
        _claim(conn, project_id, expected_revision)
        _load_milestone(conn, project_id, milestone_id)
        conn.execute("DELETE FROM agreement_milestones WHERE id = ?", (milestone_id,))
        prov.forget_milestone(conn, project_id, milestone_id)
        _renumber(conn, [m["id"] for m in _milestone_rows(conn, project_id)])
        _finish(conn, project_id)
    return get_draft(conn, project_id)


def reorder_milestones(
    conn: sqlite3.Connection, project_id: str, milestone_ids: list[str], expected_revision: int
) -> DraftOut:
    with transaction(conn):
        _claim(conn, project_id, expected_revision)
        current = [m["id"] for m in _milestone_rows(conn, project_id)]
        if sorted(milestone_ids) != sorted(current) or len(set(milestone_ids)) != len(milestone_ids):
            raise InvalidInputError(
                "The new order must list every milestone of this draft exactly once.", code="INVALID_MILESTONE_ORDER"
            )
        _renumber(conn, milestone_ids)
        _finish(conn, project_id)
    return get_draft(conn, project_id)


# ---------------------------------------------------------------- totals and review


def apply_milestone_sum(conn: sqlite3.Connection, project_id: str, expected_revision: int) -> DraftOut:
    """Replace the total with the exact Decimal milestone sum.

    Only called after explicit confirmation (the request body must say
    confirm: true). The previous total is kept until then; the draft's
    `milestone_sum` field is the suggestion shown beforehand.
    """
    with transaction(conn):
        row = _claim(conn, project_id, expected_revision)
        milestones = _milestone_rows(conn, project_id)
        if not milestones:
            raise InvalidInputError("Add milestones before using their sum as the total.", code="CANNOT_APPLY_SUM")
        if any(m["amount"] is None for m in milestones):
            raise InvalidInputError(
                "Every milestone needs an amount before their sum can be used as the total.", code="CANNOT_APPLY_SUM"
            )
        total = sum_amounts([Decimal(m["amount"]) for m in milestones])
        if total > MAX_AMOUNT:
            raise InvalidInputError(f"The milestone sum exceeds the maximum amount of {MAX_AMOUNT}.", code="CANNOT_APPLY_SUM")
        stored = format_amount(total, row["currency"])
        conn.execute("UPDATE agreement_drafts SET total_amount = ? WHERE project_id = ?", (stored, project_id))
        if not prov.same_value("total_amount", stored, row["total_amount"]):
            prov.set_manual(conn, project_id, "total_amount", stored)
        _finish(conn, project_id)
    return get_draft(conn, project_id)


def review_ai_fields(conn: sqlite3.Connection, project_id: str, expected_revision: int) -> DraftOut:
    """Mark every ai_proposed value as reviewed by a person. Not an approval."""
    with transaction(conn):
        _claim(conn, project_id, expected_revision)
        if prov.mark_reviewed(conn, project_id) == 0:
            raise InvalidInputError("There are no unreviewed AI-proposed values in this draft.", code="NOTHING_TO_REVIEW")
        _finish(conn, project_id)
    return get_draft(conn, project_id)
