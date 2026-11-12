"""Reservation accounting for invoice operations.

An operation reserves its amount against its milestone and the agreement total
from the moment the gateway allows it until it ends as FAILED or CANCELLED.
UNKNOWN (an ambiguous PayPal call) keeps the reservation until it is reconciled,
so an uncertain invoice can never be billed twice.

Totals are summed per milestone id across all of the project's operations, so
billing done under an earlier approved version still counts after a newer
version is approved.
"""

import sqlite3
from decimal import Decimal

RESERVING_STATES = ("AUTHORIZED", "CREATING", "CREATED", "SENDING", "SENT", "PAID", "UNKNOWN")
RELEASED_STATES = ("FAILED", "CANCELLED")


def reserves(state: str) -> bool:
    return state in RESERVING_STATES


def reserved_by_milestone(conn: sqlite3.Connection, project_id: str) -> dict[str, Decimal]:
    rows = conn.execute(
        f"SELECT milestone_id, amount FROM invoice_operations WHERE project_id = ? AND state IN ({','.join('?' * len(RESERVING_STATES))})",
        (project_id, *RESERVING_STATES),
    ).fetchall()
    totals: dict[str, Decimal] = {}
    for r in rows:
        totals[r["milestone_id"]] = totals.get(r["milestone_id"], Decimal(0)) + Decimal(r["amount"])
    return totals


def reserved_total(conn: sqlite3.Connection, project_id: str) -> Decimal:
    total = Decimal(0)
    for amount in reserved_by_milestone(conn, project_id).values():
        total += amount
    return total
