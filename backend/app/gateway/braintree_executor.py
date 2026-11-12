"""Braintree Sandbox payments for operations the Authorization Gateway allowed.

This is the only code that calls Braintree. Like the PayPal executor it acts on
an existing `invoice_operations` row, and such a row exists only after a gateway
ALLOW. A BLOCK creates no operation, so there is nothing here to pay.

  AUTHORIZED --client confirms "Pay"--> CREATING --Braintree accepted--> PAID
                                           |  declined / refused ------> AUTHORIZED (nothing charged; may retry)
                                           |  timeout / server error --> UNKNOWN (reservation kept)
  UNKNOWN --reconcile (search by order id)--> PAID if a successful transaction exists,
                                              AUTHORIZED only once Braintree has had time to index it
  PAID --status lookup shows voided / settlement declined--> FAILED (reservation released)

The amount, currency and order id come from the authorized operation, never from
the request. Only Braintree's published Sandbox test payment methods are used.
"""

import sqlite3
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation

from app.api.schemas.payments import OperationDetail
from app.braintree_client.client import DEAD_STATUSES, SUCCESS_STATUSES, TEST_NONCES, BraintreeClient, BraintreeError
from app.db import transaction
from app.db.helpers import now_iso
from app.errors import AppError, ConflictError
from app.gateway import executor
from app.gateway.service import get_operation
from app.identity.service import Actor, ForbiddenError

# After an uncertain sale, wait this long before trusting "Braintree has no such transaction".
RECONCILE_NOT_FOUND_AFTER = timedelta(seconds=60)
TARGET = "Braintree Sandbox"


class BraintreeUnavailableError(AppError):
    status_code = 503
    code = "BRAINTREE_NOT_CONFIGURED"


class BraintreeCallError(AppError):
    status_code = 502
    code = "BRAINTREE_ERROR"


class CurrencyUnsupported(AppError):
    status_code = 422
    code = "BRAINTREE_CURRENCY_UNSUPPORTED"


def _require_payer(actor: Actor) -> None:
    if actor.role != "client":
        raise ForbiddenError("Only the client (the payer) can pay an authorized invoice.", code="NOT_PAYER")


def _record(conn, op: sqlite3.Row, kind: str, success: bool, txn: dict | None, message: str, actor_id) -> None:
    t = txn or {}
    conn.execute(
        """INSERT INTO braintree_transactions
           (operation_id, project_id, decision_id, kind, success, transaction_id, status, amount, currency,
            merchant_account_id, order_id, card_type, card_last4, processor_response_code, processor_response_text,
            message, provider_created_at, actor_id, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (op["id"], op["project_id"], op["decision_id"], kind, 1 if success else 0, t.get("id"), t.get("status"), t.get("amount"),
         t.get("currency"), t.get("merchant_account_id"), t.get("order_id"), t.get("card_type"), t.get("card_last4"),
         t.get("processor_response_code"), t.get("processor_response_text"), (message or "")[:500], t.get("created_at"),
         actor_id, now_iso()),
    )


def _mismatch(op: sqlite3.Row, txn: dict) -> str | None:
    """Why Braintree's transaction is not this operation's payment, or None if it matches."""
    if txn.get("order_id") and txn["order_id"] != op["invoice_number"]:
        return "different order id"
    if txn.get("currency") and txn["currency"] != op["currency"]:
        return f"currency {txn['currency']}, approved {op['currency']}"
    try:
        same = txn.get("amount") is not None and Decimal(txn["amount"]) == Decimal(op["amount"])
    except InvalidOperation:
        same = False
    return None if same else f"amount {txn.get('amount')}, approved {op['amount']}"


def _describe(txn: dict) -> str:
    return f"{TARGET} transaction {txn['id']}, status {txn['status']}, {txn.get('amount')} {txn.get('currency') or ''}".strip()


def _own(op: sqlite3.Row) -> None:
    if op["payment_provider"] != "braintree":
        raise ConflictError("This invoice is not a Braintree payment.", code="PROVIDER_MISMATCH")


def _mark_paid(conn, op: sqlite3.Row, txn: dict, event: str, actor_id) -> None:
    executor._set(conn, op["id"], op["state"], "PAID", event, _describe(txn), actor_id,
                  braintree_transaction_id=txn["id"], braintree_status=txn["status"], paid_at=now_iso(),
                  last_synced_at=now_iso(), error_code=None, error_message=None)


def reconcile(conn, project_id: str, op_id: str, client: BraintreeClient, actor: Actor | None = None) -> OperationDetail:
    """Resolve an UNKNOWN Braintree payment by searching Braintree for the operation's order id."""
    op = executor._load(conn, project_id, op_id)
    _own(op)
    if op["state"] != "UNKNOWN":
        return get_operation(conn, project_id, op_id)
    who = actor.participant_id if actor else None
    try:
        found = client.search_by_order_id(op["invoice_number"])
    except BraintreeError as exc:
        with transaction(conn):
            executor._set(conn, op_id, "UNKNOWN", "UNKNOWN", "braintree_reconcile_failed", exc.message, who,
                          error_code="BRAINTREE_ERROR", error_message=exc.message)
        raise BraintreeCallError(f"Could not reconcile with Braintree: {exc.message}") from exc
    paid = [t for t in found if t["status"] in SUCCESS_STATUSES and _mismatch(op, t) is None]
    if len(paid) > 1:
        with transaction(conn):
            executor._set(conn, op_id, "UNKNOWN", "UNKNOWN", "braintree_reconcile_failed",
                          f"Braintree has {len(paid)} successful transactions for this order; check them in the Sandbox.", who,
                          error_code="BRAINTREE_DUPLICATE", error_message="More than one successful Braintree transaction exists.")
        raise BraintreeCallError("Braintree has more than one successful transaction for this invoice.", code="BRAINTREE_DUPLICATE")
    if paid:
        with transaction(conn):
            _record(conn, op, "reconcile", True, paid[0], "Found by order id.", who)
            _mark_paid(conn, op, paid[0], "braintree_reconciled_found", who)
        return get_operation(conn, project_id, op_id)
    updated = datetime.fromisoformat(op["updated_at"].replace("Z", "+00:00"))
    if datetime.now(UTC) - updated < RECONCILE_NOT_FOUND_AFTER:
        raise ConflictError(
            "Braintree shows no payment for this invoice yet, but the last attempt is too recent to be sure. "
            "Check again in a minute.", code="RECONCILE_TOO_EARLY",
        )
    with transaction(conn):
        executor._set(conn, op_id, "UNKNOWN", "AUTHORIZED", "braintree_reconciled_not_found",
                      "Braintree has no successful transaction for this order; paying is safe.", who,
                      error_code=None, error_message=None)
    return get_operation(conn, project_id, op_id)


def pay(conn, project_id: str, op_id: str, actor: Actor, client: BraintreeClient, test_card: str = "visa") -> OperationDetail:
    """Charge a Sandbox test payment method for an authorized operation (client only, explicit action)."""
    _require_payer(actor)
    if test_card not in TEST_NONCES:
        raise ConflictError("Unknown Sandbox test card.", code="INVALID_TEST_CARD")
    op = executor._maybe_mark_stale(conn, executor._load(conn, project_id, op_id))
    if op["state"] == "UNKNOWN" and op["payment_provider"] == "braintree":
        reconcile(conn, project_id, op_id, client, actor)
        op = executor._load(conn, project_id, op_id)
        if op["state"] == "PAID":
            return get_operation(conn, project_id, op_id)
    if op["state"] in ("CREATING", "SENDING"):
        raise ConflictError("A payment call for this invoice is already in progress.", code="OPERATION_IN_PROGRESS")
    if op["state"] != "AUTHORIZED":
        raise ConflictError(
            f"The invoice is {op['state']}; only an authorized invoice that has not been sent to PayPal can be paid here.",
            code="OPERATION_STATE_CONFLICT",
        )
    who = actor.participant_id

    # Pick the Sandbox merchant account for the approved currency before changing any state.
    try:
        accounts = client.merchant_accounts()
    except BraintreeError as exc:
        raise BraintreeCallError(f"Braintree is not available: {exc.message}") from exc
    account = next((a for a in accounts if a["currency"] == op["currency"] and a["default"]), None) or next(
        (a for a in accounts if a["currency"] == op["currency"]), None)
    if account is None:
        raise CurrencyUnsupported(
            f"The Braintree Sandbox account has no merchant account in {op['currency']}, the approved currency. Nothing was charged."
        )

    executor._transition(conn, op_id, ("AUTHORIZED",), "CREATING", "braintree_sale_started",
                         f"{TARGET}, merchant account {account['id']}, test card '{test_card}'", who,
                         payment_provider="braintree", attempts=op["attempts"] + 1, error_code=None, error_message=None)
    try:
        result = client.sale(amount=op["amount"], order_id=op["invoice_number"], test_card=test_card, merchant_account_id=account["id"])
    except BraintreeError as exc:
        target, event = ("UNKNOWN", "braintree_sale_uncertain") if exc.ambiguous else ("AUTHORIZED", "braintree_sale_refused")
        with transaction(conn):
            executor._set(conn, op_id, "CREATING", target, event, exc.message, who,
                          error_code="BRAINTREE_TIMEOUT" if exc.kind == "timeout" else f"BRAINTREE_{exc.kind.upper()}",
                          error_message=exc.message)
        return get_operation(conn, project_id, op_id)

    txn = result["transaction"]
    accepted = result["success"] and txn is not None and txn["status"] in SUCCESS_STATUSES
    problem = _mismatch(op, txn) if accepted else None
    with transaction(conn):
        _record(conn, op, "sale", bool(accepted and not problem), txn, result["message"], who)
        if accepted and problem:
            # Braintree charged something that does not match the authorization: never treat it as paid.
            executor._set(conn, op_id, "CREATING", "UNKNOWN", "braintree_sale_mismatch", f"{_describe(txn)}: {problem}", who,
                          error_code="BRAINTREE_MISMATCH",
                          error_message=f"Braintree's transaction {txn['id']} does not match the authorization ({problem}).")
        elif accepted:
            _mark_paid(conn, {**dict(op), "state": "CREATING"}, txn, "braintree_paid", who)
        else:
            declined = txn is not None
            detail = (f"{_describe(txn)}: {txn.get('processor_response_text') or result['message']}" if declined
                      else f"Braintree refused the request: {result['message']}")
            executor._set(conn, op_id, "CREATING", "AUTHORIZED", "braintree_declined" if declined else "braintree_rejected", detail, who,
                          error_code="BRAINTREE_DECLINED" if declined else "BRAINTREE_REJECTED",
                          error_message=(detail + " Nothing was charged.")[:500])
    return get_operation(conn, project_id, op_id)


def refresh(conn, project_id: str, op_id: str, actor: Actor, client: BraintreeClient) -> OperationDetail:
    """Read the transaction's current status from Braintree (and reconcile an UNKNOWN payment)."""
    op = executor._maybe_mark_stale(conn, executor._load(conn, project_id, op_id))
    _own(op)
    if op["state"] == "UNKNOWN":
        return reconcile(conn, project_id, op_id, client, actor)
    if not op["braintree_transaction_id"]:
        return get_operation(conn, project_id, op_id)
    who = actor.participant_id
    try:
        txn = client.find(op["braintree_transaction_id"])
    except BraintreeError as exc:
        raise BraintreeCallError(f"Could not read the transaction from Braintree: {exc.message}") from exc
    if txn is None:
        raise BraintreeCallError("Braintree no longer has this transaction.", code="BRAINTREE_NOT_FOUND")
    problem = "different transaction id" if txn["id"] != op["braintree_transaction_id"] else _mismatch(op, txn)
    with transaction(conn):
        if problem:
            executor._set(conn, op_id, op["state"], op["state"], "braintree_sync_rejected", f"{_describe(txn)}: {problem}", who,
                          error_code="BRAINTREE_MISMATCH", error_message=f"Braintree's answer does not match this payment ({problem}).")
        else:
            _record(conn, op, "lookup", txn["status"] in SUCCESS_STATUSES, txn, "", who)
            new_state = "FAILED" if txn["status"] in DEAD_STATUSES else op["state"]
            executor._set(conn, op_id, op["state"], new_state, "braintree_synced", _describe(txn), who,
                          braintree_status=txn["status"], last_synced_at=now_iso())
    if problem:
        raise BraintreeCallError(f"Braintree's answer does not match this payment ({problem}).", code="BRAINTREE_MISMATCH")
    return get_operation(conn, project_id, op_id)


def history(conn, project_id: str, op_id: str) -> list[dict]:
    """Every recorded Braintree answer for one operation, oldest first."""
    rows = conn.execute(
        """SELECT kind, success, transaction_id, status, amount, currency, merchant_account_id, order_id, card_type,
                  card_last4, processor_response_code, processor_response_text, message, provider_created_at, created_at
           FROM braintree_transactions WHERE operation_id = ? AND project_id = ? ORDER BY id""",
        (op_id, project_id),
    ).fetchall()
    return [{**dict(r), "success": bool(r["success"])} for r in rows]


# ---------------------------------------------------------------- client construction and status


def status(settings, app_state=None) -> dict:
    """Configuration status for the UI. Never includes credentials."""
    from app.braintree_client import config as bt_config

    client = getattr(app_state, "braintree_client", None) if app_state is not None else None
    issue = None if client is not None else bt_config.problem(settings)
    if issue:
        return {"environment": "sandbox", "configured": False, "message": issue, "api_calls": 0}
    return {
        "environment": "sandbox", "configured": True,
        "message": "Payments are charged in the Braintree Sandbox with Braintree's test cards. No real money moves.",
        "api_calls": getattr(client, "api_calls", 0) if client is not None else 0,
    }


def client_for(app_state, settings) -> BraintreeClient:
    """The app's Braintree client (one per process)."""
    from app.braintree_client import config as bt_config

    existing = getattr(app_state, "braintree_client", None)
    if existing is not None:
        return existing
    try:
        cfg = bt_config.load(settings)
    except bt_config.BraintreeConfigError as exc:
        raise BraintreeUnavailableError(str(exc)) from exc
    app_state.braintree_client = BraintreeClient(cfg)
    return app_state.braintree_client


def check_connection(client: BraintreeClient) -> dict:
    """One real request to Braintree. Returns only non-secret facts."""
    try:
        accounts = client.merchant_accounts()
    except BraintreeError as exc:
        return {"configured": True, "authenticated": False, "message": exc.message, "merchant_accounts": []}
    return {
        "configured": True, "authenticated": True,
        "message": f"Connected to the {TARGET}. {len(accounts)} merchant account(s) found.",
        "merchant_accounts": [{"id": a["id"], "currency": a["currency"], "default": a["default"]} for a in accounts],
    }
