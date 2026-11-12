"""Deterministic Authorization Gateway (Phase 5).

The gateway is the only component that decides ALLOW or BLOCK for an invoice
request, and (through app.gateway.executor) the only path to PayPal.

Its only authoritative input is the latest agreement version approved by both
participants, read from the database inside the same transaction that records
the decision. It never reads drafts, conversation, memories, AI proposals or
assistant output, and it never trusts versions, hashes, approval states or
results supplied by the caller. No language model is involved in any decision.

Every decision (ALLOW or BLOCK) is recorded in gateway_decisions, which is
append-only. An ALLOW also creates an invoice operation in state AUTHORIZED,
which reserves the amount. Evaluation, the decision row and the reservation are
one BEGIN IMMEDIATE transaction, so concurrent requests are serialized and
cannot both reserve the same balance.
"""

import json
import sqlite3
from decimal import Decimal

from app.agreements.validation import MoneyError, format_amount, parse_amount
from app.agreements.versions import service as versions
from app.api.schemas.payments import (
    Balances,
    Check,
    DecisionOut,
    InvoiceRequest,
    MilestoneBalance,
    OperationDetail,
    OperationEventOut,
    OperationOut,
)
from app.db import read_snapshot, transaction
from app.db.helpers import new_id, now_iso
from app.errors import NotFoundError
from app.gateway import ledger
from app.identity.service import Actor

# Order used to pick the primary reason when several rules fail.
PRECEDENCE = [
    "INVALID_REQUEST",
    "DUPLICATE_REQUEST",
    "REQUESTER_NOT_INVOICER",
    "NO_FROZEN_VERSION",
    "NO_APPROVED_VERSION",
    "INVALID_HASH_CHAIN",
    "UNKNOWN_MILESTONE",
    "CURRENCY_MISMATCH",
    "INVALID_AMOUNT",
    "PAYEE_MISMATCH",
    "RECIPIENT_DETAILS_MISSING",
    "MILESTONE_AMOUNT_EXCEEDED",
    "MILESTONE_ALREADY_BILLED",
    "MILESTONE_BALANCE_EXCEEDED",
    "AMOUNT_EXCEEDS_TOTAL",
    "AGREEMENT_BALANCE_EXCEEDED",
]


# ---------------------------------------------------------------- authoritative agreement


def _authoritative(conn: sqlite3.Connection, project_id: str):
    """(all versions, latest fully approved version or None). Must run in a transaction."""
    loaded = versions._load_versions(conn, project_id)
    approved = [v for v in loaded if v.fully_approved]
    return loaded, (approved[-1] if approved else None)


# ---------------------------------------------------------------- output helpers


def _operation_out(row: sqlite3.Row) -> OperationOut:
    return OperationOut(
        **{k: row[k] for k in (
            "id", "decision_id", "version_no", "content_hash", "milestone_id", "milestone_name", "amount", "currency",
            "recipient_name", "recipient_email", "description", "invoice_number", "state", "paypal_invoice_id",
            "paypal_status", "recipient_view_url", "error_code", "error_message", "attempts", "created_at",
            "paypal_created_at", "sent_at", "last_synced_at", "updated_at",
            "payment_provider", "braintree_transaction_id", "braintree_status", "paid_at",
        )},
        reserves_funds=ledger.reserves(row["state"]),
    )


def _decision_out(conn: sqlite3.Connection, row: sqlite3.Row) -> DecisionOut:
    op = conn.execute("SELECT * FROM invoice_operations WHERE decision_id = ?", (row["id"],)).fetchone()
    who = None
    if row["requested_by"]:
        p = conn.execute("SELECT display_name FROM participants WHERE id = ?", (row["requested_by"],)).fetchone()
        who = p["display_name"] if p else None
    return DecisionOut(
        id=row["id"],
        project_id=row["project_id"],
        decision=row["decision"],
        reason_code=row["reason_code"],
        reason_codes=json.loads(row["reason_codes_json"]),
        explanation=row["explanation"],
        milestone_id=row["milestone_id"],
        amount=row["amount"],
        currency=row["currency"],
        payee_participant_id=row["payee_participant_id"],
        idempotency_key=row["idempotency_key"],
        source=row["source"],
        requested_by_name=who,
        version_no=row["version_no"],
        content_hash=row["content_hash"],
        checks=[Check(**c) for c in json.loads(row["checks_json"])],
        duplicate_of=row["duplicate_of"],
        operation=_operation_out(op) if op else None,
        created_at=row["created_at"],
    )


def get_decision(conn: sqlite3.Connection, project_id: str, decision_id: str) -> DecisionOut:
    row = conn.execute("SELECT * FROM gateway_decisions WHERE id = ? AND project_id = ?", (decision_id, project_id)).fetchone()
    if row is None:
        raise NotFoundError("Decision not found.", code="DECISION_NOT_FOUND")
    return _decision_out(conn, row)


def list_decisions(conn: sqlite3.Connection, project_id: str, limit: int = 100) -> list[DecisionOut]:
    with read_snapshot(conn):
        rows = conn.execute(
            "SELECT * FROM gateway_decisions WHERE project_id = ? ORDER BY created_at DESC, rowid DESC LIMIT ?", (project_id, limit)
        ).fetchall()
        return [_decision_out(conn, r) for r in rows]


def list_operations(conn: sqlite3.Connection, project_id: str) -> list[OperationOut]:
    rows = conn.execute(
        "SELECT * FROM invoice_operations WHERE project_id = ? ORDER BY created_at DESC, rowid DESC", (project_id,)
    ).fetchall()
    return [_operation_out(r) for r in rows]


def get_operation(conn: sqlite3.Connection, project_id: str, operation_id: str) -> OperationDetail:
    row = conn.execute("SELECT * FROM invoice_operations WHERE id = ? AND project_id = ?", (operation_id, project_id)).fetchone()
    if row is None:
        raise NotFoundError("Invoice not found.", code="INVOICE_NOT_FOUND")
    events = conn.execute(
        """SELECT e.from_state, e.to_state, e.event, e.detail, e.created_at, p.display_name AS actor_name
           FROM invoice_operation_events e LEFT JOIN participants p ON p.id = e.actor_id
           WHERE e.operation_id = ? ORDER BY e.id""",
        (operation_id,),
    ).fetchall()
    return OperationDetail(**_operation_out(row).model_dump(), events=[OperationEventOut(**dict(e)) for e in events])


def record_event(conn, operation_id, from_state, to_state, event, detail="", actor_id=None) -> None:
    conn.execute(
        "INSERT INTO invoice_operation_events (operation_id, from_state, to_state, event, detail, actor_id, created_at)"
        " VALUES (?, ?, ?, ?, ?, ?, ?)",
        (operation_id, from_state, to_state, event, detail[:1000], actor_id, now_iso()),
    )


# ---------------------------------------------------------------- balances (read-only)


def balances(conn: sqlite3.Connection, project_id: str) -> Balances:
    with read_snapshot(conn):
        _, approved = _authoritative(conn, project_id)
        if approved is None:
            return Balances(
                has_approved_version=False, version_no=None, content_hash=None, currency=None, approved_total=None,
                reserved_or_billed=None, remaining=None, client_participant_id=None, client_name=None,
                recipient_email=None, milestones=[],
                explanation="No version is approved by both parties, so nothing can be invoiced.",
            )
        terms = approved.snapshot["terms"]
        client = approved.snapshot["participants"]["client"]
        cur = terms["currency"]
        by_ms = ledger.reserved_by_milestone(conn, project_id)
        total_reserved = ledger.reserved_total(conn, project_id)
    milestones = []
    for m in terms["milestones"]:
        approved_amount = Decimal(m["amount"])
        used = by_ms.get(m["milestone_id"], Decimal(0))
        remaining = max(approved_amount - used, Decimal(0))
        status = "fully_billed" if remaining == 0 else ("partially_billed" if used > 0 else "unbilled")
        milestones.append(
            MilestoneBalance(
                milestone_id=m["milestone_id"], name=m["name"], approved_amount=format_amount(approved_amount, cur),
                reserved_or_billed=format_amount(used, cur), remaining=format_amount(remaining, cur), status=status,
            )
        )
    total = Decimal(terms["total_amount"])
    return Balances(
        has_approved_version=True,
        version_no=approved.number,
        content_hash=approved.row["content_hash"],
        currency=cur,
        approved_total=format_amount(total, cur),
        reserved_or_billed=format_amount(total_reserved, cur),
        remaining=format_amount(max(total - total_reserved, Decimal(0)), cur),
        client_participant_id=client["participant_id"],
        client_name=client["display_name"],
        recipient_email=client.get("billing_email"),
        milestones=milestones,
        explanation=f"Balances are computed from version {approved.number}, the latest version approved by both parties, "
        "minus every authorized, pending or issued invoice. Failed and cancelled invoices release their amount.",
    )


# ---------------------------------------------------------------- decisions


def _insert_decision(conn, *, project_id, actor_id, source, key, raw, req_fields, decision, codes, explanation,
                     checks, version=None, duplicate_of=None) -> str:
    decision_id = new_id()
    conn.execute(
        """INSERT INTO gateway_decisions (id, project_id, requested_by, source, idempotency_key, request_json, milestone_id,
               amount, currency, payee_participant_id, decision, reason_code, reason_codes_json, explanation, checks_json,
               version_id, version_no, content_hash, duplicate_of, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            decision_id, project_id, actor_id, source, key[:100], json.dumps(raw, sort_keys=True, default=str),
            req_fields.get("milestone_id"), req_fields.get("amount"), req_fields.get("currency"),
            req_fields.get("payee_participant_id"), decision, codes[0] if codes else "AUTHORIZED",
            json.dumps(codes), explanation, json.dumps([c.model_dump() for c in checks]),
            version.row["id"] if version else None, version.number if version else None,
            version.row["content_hash"] if version else None, duplicate_of, now_iso(),
        ),
    )
    return decision_id


def record_invalid_request(conn: sqlite3.Connection, project_id: str, actor: Actor, raw: dict, source: str, problems: str) -> DecisionOut:
    """Log a BLOCK for a request that did not even match the schema (e.g. from the Payment Agent)."""
    key = str(raw.get("idempotency_key") or f"invalid-{new_id()}")
    with transaction(conn):
        decision_id = _insert_decision(
            conn, project_id=project_id, actor_id=actor.participant_id, source=source, key=key, raw=raw,
            req_fields={k: str(raw[k])[:100] for k in ("milestone_id", "amount", "currency", "payee_participant_id") if k in raw and raw[k] is not None},
            decision="BLOCK", codes=["INVALID_REQUEST"],
            explanation=f"Blocked: the request is not a valid invoice request ({problems}).",
            checks=[Check(rule="request_schema", passed=False, detail=problems[:300])],
        )
    return get_decision(conn, project_id, decision_id)


def request_invoice(conn: sqlite3.Connection, project_id: str, actor: Actor, req: InvoiceRequest, source: str) -> DecisionOut:
    """Evaluate one invoice request deterministically, record the decision and, if allowed, reserve it."""
    raw = req.model_dump()
    with transaction(conn):
        decision_id = _evaluate_and_record(conn, project_id, actor, req, raw, source)
    return get_decision(conn, project_id, decision_id)


def _evaluate_and_record(conn, project_id: str, actor: Actor, req: InvoiceRequest, raw: dict, source: str) -> str:
    fields = {"milestone_id": req.milestone_id, "amount": req.amount, "currency": req.currency, "payee_participant_id": req.payee_participant_id}
    common = dict(project_id=project_id, actor_id=actor.participant_id, source=source, key=req.idempotency_key, raw=raw, req_fields=fields)

    # Idempotency: a key can be used once. A repeat is logged and blocked; it
    # never creates a second reservation or invoice.
    first = conn.execute(
        "SELECT id, decision FROM gateway_decisions WHERE project_id = ? AND idempotency_key = ? ORDER BY rowid LIMIT 1",
        (project_id, req.idempotency_key),
    ).fetchone()
    if first is not None:
        return _insert_decision(
            conn, **common, decision="BLOCK", codes=["DUPLICATE_REQUEST"], duplicate_of=first["id"],
            explanation=f"Blocked: idempotency key already used by decision {first['id'][:8]}… ({first['decision']}). "
            "Nothing new was reserved or invoiced.",
            checks=[Check(rule="idempotency", passed=False, detail="This idempotency key was already used in this project.")],
        )

    checks: list[Check] = []
    failed: list[str] = []

    def check(rule: str, ok: bool, detail: str, code: str | None = None) -> bool:
        checks.append(Check(rule=rule, passed=ok, detail=detail))
        if not ok and code and code not in failed:
            failed.append(code)
        return ok

    def block(explanation: str, version=None) -> str:
        ordered = sorted(failed, key=PRECEDENCE.index)
        return _insert_decision(conn, **common, decision="BLOCK", codes=ordered, explanation=explanation, checks=checks, version=version)

    check("idempotency", True, "Idempotency key not used before.")
    check("requester_role", actor.role == "freelancer",
          f"Requested by the {actor.role}." if actor.role == "freelancer" else "Only the freelancer (the invoicer) can request invoices.",
          "REQUESTER_NOT_INVOICER")

    all_versions, approved = _authoritative(conn, project_id)
    if not all_versions:
        check("approved_version", False, "No agreement version has been frozen.", "NO_FROZEN_VERSION")
        return block("Blocked: no agreement version has been frozen, so nothing is agreed.")
    if approved is None:
        check("approved_version", False, "No version is approved by both the freelancer and the client.", "NO_APPROVED_VERSION")
        return block("Blocked: no agreement version is approved by both parties.")
    check("approved_version", True, f"Version {approved.number} is the latest version approved by both parties.")

    chain = versions.verify_chain(conn, project_id)
    if not check("hash_chain", chain.status == "verified", f"Hash chain {chain.status} ({chain.versions_checked} version(s)).", "INVALID_HASH_CHAIN"):
        return block("Blocked: the agreement hash chain does not verify, so the approved terms cannot be trusted.", approved)

    terms = approved.snapshot["terms"]
    cur = terms["currency"]
    milestone = next((m for m in terms["milestones"] if m["milestone_id"] == req.milestone_id), None)
    check("milestone_exists", milestone is not None,
          f"Milestone '{milestone['name']}' is in version {approved.number}." if milestone else f"Milestone {req.milestone_id} is not in version {approved.number}.",
          "UNKNOWN_MILESTONE")
    check("currency", req.currency == cur, f"Requested {req.currency}; approved currency is {cur}.", "CURRENCY_MISMATCH")

    amount = None
    try:
        amount = parse_amount(req.amount, cur)
        check("amount_valid", True, f"{format_amount(amount, cur)} {cur} is a valid amount.")
    except MoneyError as exc:
        check("amount_valid", False, str(exc), "INVALID_AMOUNT")

    client = approved.snapshot["participants"]["client"]
    check("payee", req.payee_participant_id == client["participant_id"],
          f"Invoice recipient must be the approved client {client['display_name']}.", "PAYEE_MISMATCH")
    recipient_email = client.get("billing_email")
    check("recipient_details", bool(recipient_email),
          "Approved client invoice email: " + (recipient_email if recipient_email else
              "missing. The client must set an invoice email, then a new version must be frozen and approved by both."),
          "RECIPIENT_DETAILS_MISSING")

    if milestone is not None and amount is not None:
        approved_ms = Decimal(milestone["amount"])
        used = ledger.reserved_by_milestone(conn, project_id).get(milestone["milestone_id"], Decimal(0))
        remaining_ms = max(approved_ms - used, Decimal(0))
        check("milestone_amount", amount <= approved_ms,
              f"Requested {format_amount(amount, cur)}; approved milestone amount {format_amount(approved_ms, cur)}.", "MILESTONE_AMOUNT_EXCEEDED")
        if remaining_ms == 0:
            check("milestone_balance", False, f"Milestone already fully invoiced or reserved ({format_amount(used, cur)}).", "MILESTONE_ALREADY_BILLED")
        else:
            check("milestone_balance", amount <= remaining_ms,
                  f"Milestone remaining {format_amount(remaining_ms, cur)} after {format_amount(used, cur)} reserved or billed.",
                  "MILESTONE_BALANCE_EXCEEDED")

    if amount is not None:
        total = Decimal(terms["total_amount"])
        reserved = ledger.reserved_total(conn, project_id)
        remaining_total = max(total - reserved, Decimal(0))
        check("agreement_total", amount <= total, f"Approved total {format_amount(total, cur)}.", "AMOUNT_EXCEEDS_TOTAL")
        check("agreement_balance", amount <= remaining_total,
              f"Agreement remaining {format_amount(remaining_total, cur)} after {format_amount(reserved, cur)} reserved or billed.",
              "AGREEMENT_BALANCE_EXCEEDED")

    if failed:
        first_failed = next(c for c in checks if not c.passed)
        return block(f"Blocked by version {approved.number}: {first_failed.detail}", approved)

    explanation = (
        f"Allowed: {format_amount(amount, cur)} {cur} for milestone '{milestone['name']}' is within version {approved.number}, "
        f"approved by both parties (hash {approved.row['content_hash'][:12]}…). The amount is now reserved."
    )
    decision_id = _insert_decision(conn, **common, decision="ALLOW", codes=[], explanation=explanation, checks=checks, version=approved)
    op_id, ts = new_id(), now_iso()
    conn.execute(
        """INSERT INTO invoice_operations (id, decision_id, project_id, version_id, version_no, content_hash, milestone_id,
               milestone_name, amount, currency, recipient_email, recipient_name, description, invoice_number, state,
               created_at, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'AUTHORIZED', ?, ?)""",
        (
            op_id, decision_id, project_id, approved.row["id"], approved.number, approved.row["content_hash"],
            milestone["milestone_id"], milestone["name"], format_amount(amount, cur), cur, recipient_email,
            client["display_name"], req.description or f"{terms['title']}: {milestone['name']}",
            "PP-" + op_id[:20], ts, ts,
        ),
    )
    record_event(conn, op_id, None, "AUTHORIZED", "gateway_allow", f"Decision {decision_id}", actor.participant_id)
    return decision_id
