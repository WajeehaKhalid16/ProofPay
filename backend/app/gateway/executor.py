"""Executes gateway-authorized invoice operations against PayPal Sandbox (Phase 6).

This is the ONLY code that calls PayPal. It never decides whether an invoice is
allowed: it only acts on an invoice operation the gateway already authorized,
using the amount, currency, recipient and description frozen into that
operation from the approved agreement.

State machine (every change is recorded in invoice_operation_events):
  AUTHORIZED --create--> CREATING --ok--> CREATED --send--> SENDING --ok--> SENT --sync--> PAID
                             |  definite 4xx --> FAILED (reservation released)
                             |  timeout / 5xx --> UNKNOWN (reservation kept)
  UNKNOWN --reconcile (search by invoice_number)--> CREATED / SENT / ... if found,
                                                    AUTHORIZED if not found (then safe to create)
  AUTHORIZED / CREATED / SENT / UNKNOWN --cancel--> CANCELLED (reservation released)

Persisting CREATING/SENDING before calling PayPal, a unique invoice_number per
operation, the PayPal-Request-Id header, and reconciliation before any retry
prevent duplicate invoices, including after crashes and ambiguous timeouts.
"""

import json
import sqlite3
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from urllib.parse import urlparse

from app.api.schemas.payments import OperationDetail
from app.db import transaction
from app.db.helpers import now_iso
from app.errors import AppError, ConflictError, NotFoundError
from app.gateway.service import get_operation, record_event
from app.identity.service import Actor, ForbiddenError
from app.paypal.client import PayPalClient, PayPalError, payer_link, recipient_view_url

STATUS_TO_STATE = {
    "DRAFT": "CREATED",
    "SENT": "SENT", "UNPAID": "SENT", "SCHEDULED": "SENT", "PAYMENT_PENDING": "SENT", "PARTIALLY_PAID": "SENT", "SHARED": "SENT",
    "PAID": "PAID", "MARKED_AS_PAID": "PAID", "PAID_EXTERNAL": "PAID",
    # Refunds keep state PAID; paypal_status shows the refund (see README limitations).
    "REFUNDED": "PAID", "PARTIALLY_REFUNDED": "PAID", "MARKED_AS_REFUNDED": "PAID", "REFUNDED_EXTERNAL": "PAID",
    "CANCELLED": "CANCELLED", "AUTO_CANCELLED": "CANCELLED",
}
IN_FLIGHT_STALE_AFTER = timedelta(minutes=2)


class PayPalUnavailableError(AppError):
    status_code = 503
    code = "PAYPAL_NOT_CONFIGURED"


class PayPalCallError(AppError):
    status_code = 502
    code = "PAYPAL_ERROR"


def _require_invoicer(actor: Actor) -> None:
    if actor.role != "freelancer":
        raise ForbiddenError("Only the freelancer (the invoicer) can create, send or cancel invoices.", code="NOT_INVOICER")


def _load(conn, project_id, op_id) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM invoice_operations WHERE id = ? AND project_id = ?", (op_id, project_id)).fetchone()
    if row is None:
        raise NotFoundError("Invoice not found.", code="INVOICE_NOT_FOUND")
    return row


_UPDATABLE = {
    "state", "updated_at", "paypal_invoice_id", "paypal_status", "recipient_view_url", "error_code", "error_message",
    "attempts", "paypal_created_at", "sent_at", "last_synced_at",
    "payment_provider", "braintree_transaction_id", "braintree_status", "paid_at",
}


def _require_paypal_operation(op: sqlite3.Row) -> None:
    """PayPal actions never touch an operation that is being, or was, paid through Braintree."""
    if op["payment_provider"] == "braintree" and op["state"] != "AUTHORIZED":
        raise ConflictError(
            "This invoice was paid through Braintree; PayPal actions do not apply to it.", code="PROVIDER_MISMATCH"
        )


def _set(conn, op_id, from_state, to_state, event, detail="", actor_id=None, **fields) -> None:
    cols = {"state": to_state, "updated_at": now_iso(), **fields}
    unknown = set(cols) - _UPDATABLE
    if unknown:  # column names are never built from input, but keep the SQL closed anyway
        raise ValueError(f"Not an updatable invoice column: {sorted(unknown)}")
    assignments = ", ".join(f"{k} = ?" for k in cols)
    conn.execute(f"UPDATE invoice_operations SET {assignments} WHERE id = ?", (*cols.values(), op_id))
    record_event(conn, op_id, from_state, to_state, event, detail, actor_id)


def _transition(conn, op_id, expected: tuple[str, ...], to_state, event, detail="", actor_id=None, **fields) -> sqlite3.Row:
    """Atomically move an operation from one of `expected` states. Returns the row before the change."""
    with transaction(conn):
        row = conn.execute("SELECT * FROM invoice_operations WHERE id = ?", (op_id,)).fetchone()
        if row["state"] not in expected:
            raise ConflictError(
                f"The invoice is {row['state']}; this action needs {' or '.join(expected)}.", code="OPERATION_STATE_CONFLICT"
            )
        _set(conn, op_id, row["state"], to_state, event, detail, actor_id, **fields)
        return row


def _error_fields(exc: PayPalError) -> dict:
    code = "PAYPAL_TIMEOUT" if exc.__class__.__name__ == "PayPalTimeout" else (exc.name or "PAYPAL_ERROR")
    detail = exc.message + (f" (debug id {exc.debug_id})" if exc.debug_id else "")
    return {"error_code": code[:60], "error_message": detail[:500]}


def _invoice_payload(op: sqlite3.Row) -> dict:
    return {
        "detail": {
            "invoice_number": op["invoice_number"],
            "currency_code": op["currency"],
            "reference": f"ProofPay agreement v{op['version_no']}",
            "note": (
                f"Milestone '{op['milestone_name']}' under agreement version {op['version_no']} "
                f"(hash {op['content_hash'][:16]}…), approved by both parties in ProofPay. PayPal Sandbox test invoice."
            ),
            "memo": f"ProofPay operation {op['id']}",
        },
        "primary_recipients": [
            {"billing_info": {"email_address": op["recipient_email"], "name": {"given_name": op["recipient_name"][:140]}}}
        ],
        "items": [
            {
                "name": op["milestone_name"][:200],
                "description": op["description"][:1000],
                "quantity": "1",
                "unit_amount": {"currency_code": op["currency"], "value": op["amount"]},
                "unit_of_measure": "AMOUNT",
            }
        ],
    }


def _check_invoice_matches(op: sqlite3.Row, invoice: dict) -> None:
    """Refuse a PayPal invoice that is not this operation's invoice with the approved amount.

    Checked whenever PayPal returns an invoice (create, reconcile, status sync): the invoice number,
    the invoice id once one is stored, the currency and the total. Fields PayPal leaves out are skipped.
    """
    def mismatch(what: str):
        return PayPalCallError(f"PayPal returned an invoice that does not match this operation ({what}).", code="PAYPAL_MISMATCH")

    number = (invoice.get("detail") or {}).get("invoice_number")
    if number and number != op["invoice_number"]:
        raise mismatch("different invoice number")
    if op["paypal_invoice_id"] and invoice.get("id") and invoice["id"] != op["paypal_invoice_id"]:
        raise mismatch("different invoice id")
    currency = (invoice.get("detail") or {}).get("currency_code")
    if currency and currency != op["currency"]:
        raise mismatch(f"currency {currency}, approved {op['currency']}")
    amount = invoice.get("amount") if isinstance(invoice.get("amount"), dict) else None
    if amount:
        if amount.get("currency_code") and amount["currency_code"] != op["currency"]:
            raise mismatch(f"currency {amount['currency_code']}, approved {op['currency']}")
        if amount.get("value") is not None:
            try:
                same = Decimal(str(amount["value"])) == Decimal(op["amount"])
            except InvalidOperation:
                same = False
            if not same:
                raise mismatch(f"amount {amount['value']}, approved {op['amount']}")


def _check_id_unclaimed(conn, op_id: str, invoice: dict) -> None:
    """Refuse a PayPal invoice id that another operation already holds (it would be a different invoice)."""
    invoice_id = invoice.get("id")
    if invoice_id and conn.execute(
        "SELECT 1 FROM invoice_operations WHERE paypal_invoice_id = ? AND id != ?", (invoice_id, op_id)
    ).fetchone():
        raise PayPalCallError(
            f"PayPal returned invoice id {invoice_id}, which is already linked to another ProofPay invoice. "
            "Check this invoice in PayPal before trying again.",
            code="PAYPAL_ID_CONFLICT",
        )


def _apply_invoice(conn, op_id: str, invoice: dict, event: str, actor_id=None) -> None:
    """Store PayPal's view of the invoice (status, id, link) on the operation."""
    with transaction(conn):
        row = conn.execute("SELECT * FROM invoice_operations WHERE id = ?", (op_id,)).fetchone()
        status = str(invoice.get("status") or "")
        new_state = STATUS_TO_STATE.get(status, row["state"])
        fields = {"paypal_status": status or row["paypal_status"], "last_synced_at": now_iso()}
        if invoice.get("id") and not row["paypal_invoice_id"]:
            fields["paypal_invoice_id"] = invoice["id"]
        url = recipient_view_url(invoice)
        if url:
            fields["recipient_view_url"] = url
        if new_state == "SENT" and not row["sent_at"]:
            fields["sent_at"] = now_iso()
        _set(conn, op_id, row["state"], new_state, event, f"PayPal status {status or 'unknown'}", actor_id, **fields)


def _maybe_mark_stale(conn, op: sqlite3.Row) -> sqlite3.Row:
    """An in-flight state left behind by a crash becomes UNKNOWN, so it gets reconciled, never repeated."""
    if op["state"] in ("CREATING", "SENDING"):
        updated = datetime.fromisoformat(op["updated_at"].replace("Z", "+00:00"))
        if datetime.now(UTC) - updated > IN_FLIGHT_STALE_AFTER:
            target = "UNKNOWN" if op["state"] == "CREATING" else "CREATED"
            with transaction(conn):
                _set(conn, op["id"], op["state"], target, "stale_in_flight", "A previous PayPal call never finished; reconciling.")
            return _load(conn, op["project_id"], op["id"])
    return op


def reconcile(conn, project_id: str, op_id: str, client: PayPalClient, actor: Actor | None = None) -> OperationDetail:
    """Resolve an UNKNOWN operation by searching PayPal for its unique invoice number."""
    op = _load(conn, project_id, op_id)
    _require_paypal_operation(op)
    if op["state"] != "UNKNOWN":
        return get_operation(conn, project_id, op_id)
    try:
        matches = client.search_by_invoice_number(op["invoice_number"])
    except PayPalError as exc:
        with transaction(conn):
            _set(conn, op_id, "UNKNOWN", "UNKNOWN", "reconcile_failed", exc.message, actor.participant_id if actor else None, **_error_fields(exc))
        raise PayPalCallError(f"Could not reconcile with PayPal: {exc.message}") from exc
    match = next((m for m in matches if (m.get("detail") or {}).get("invoice_number") == op["invoice_number"]), None)
    if match is None:
        with transaction(conn):
            _set(conn, op_id, "UNKNOWN", "AUTHORIZED", "reconciled_not_found",
                 "PayPal has no invoice with this number; creating it is safe.", actor.participant_id if actor else None,
                 error_code=None, error_message=None)
    else:
        full = client.get_invoice(match["id"]) if match.get("id") else match
        try:
            _check_invoice_matches(op, full)
            _check_id_unclaimed(conn, op_id, full)
        except PayPalCallError as exc:
            with transaction(conn):
                _set(conn, op_id, "UNKNOWN", "UNKNOWN", "reconcile_failed", exc.message, actor.participant_id if actor else None,
                     error_code=exc.code, error_message=exc.message[:500])
            raise
        with transaction(conn):
            _set(conn, op_id, "UNKNOWN", "CREATED", "reconciled_found", f"Found PayPal invoice {full.get('id')}",
                 actor.participant_id if actor else None, paypal_invoice_id=full.get("id"),
                 paypal_created_at=op["paypal_created_at"] or now_iso(), error_code=None, error_message=None)
        _apply_invoice(conn, op_id, full, "reconciled_status", actor.participant_id if actor else None)
    return get_operation(conn, project_id, op_id)


def create_and_send(conn, project_id: str, op_id: str, actor: Actor, client: PayPalClient) -> OperationDetail:
    """Create (if needed) and send the PayPal invoice for an authorized operation."""
    _require_invoicer(actor)
    op = _maybe_mark_stale(conn, _load(conn, project_id, op_id))
    _require_paypal_operation(op)
    if op["state"] in ("CREATING", "SENDING"):
        raise ConflictError("A PayPal call for this invoice is already in progress.", code="OPERATION_IN_PROGRESS")
    if op["state"] in ("SENT", "PAID", "CANCELLED", "FAILED"):
        raise ConflictError(f"The invoice is already {op['state']}.", code="OPERATION_STATE_CONFLICT")

    if op["state"] == "UNKNOWN":
        reconcile(conn, project_id, op_id, client, actor)
        op = _load(conn, project_id, op_id)

    if op["state"] == "AUTHORIZED":
        _transition(conn, op_id, ("AUTHORIZED",), "CREATING", "create_started", api_target(client.config), actor.participant_id,
                    attempts=op["attempts"] + 1, error_code=None, error_message=None, payment_provider="paypal")
        try:
            invoice = client.create_invoice(_invoice_payload(op), request_id=f"create-{op_id}")
        except PayPalError as exc:
            # A duplicate invoice number means PayPal already holds an invoice for this operation
            # (an earlier attempt succeeded), so it must be reconciled, not marked failed.
            duplicate = "DUPLICATE_INVOICE_NUMBER" in getattr(exc, "issues", [])
            # Rejected credentials or a rate limit mean PayPal refused before creating anything:
            # the authorization stays usable, so the same operation can be tried again later.
            not_attempted = exc.status in (401, 403, 429) and not duplicate
            if exc.ambiguous or duplicate:
                target, event = "UNKNOWN", "create_uncertain"
            elif not_attempted:
                target, event = "AUTHORIZED", "create_refused_retryable"
            else:
                target, event = "FAILED", "create_failed"
            with transaction(conn):
                _set(conn, op_id, "CREATING", target, event, exc.message, actor.participant_id, **_error_fields(exc))
            return get_operation(conn, project_id, op_id)
        try:
            _check_invoice_matches(op, invoice)
            _check_id_unclaimed(conn, op_id, invoice)
        except PayPalCallError as exc:
            # PayPal did create something, but it cannot be linked safely: keep the reservation and
            # leave the operation UNKNOWN with the reason, never stuck in CREATING.
            with transaction(conn):
                _set(conn, op_id, "CREATING", "UNKNOWN", "create_unlinkable", exc.message, actor.participant_id,
                     error_code=exc.code, error_message=exc.message[:500])
            return get_operation(conn, project_id, op_id)
        with transaction(conn):
            _set(conn, op_id, "CREATING", "CREATED", "created", f"PayPal invoice {invoice.get('id')}", actor.participant_id,
                 paypal_invoice_id=invoice.get("id"), paypal_status=invoice.get("status"), paypal_created_at=now_iso(),
                 recipient_view_url=recipient_view_url(invoice))
        op = _load(conn, project_id, op_id)

    if op["state"] == "CREATED":
        _transition(conn, op_id, ("CREATED",), "SENDING", "send_started", "", actor.participant_id)
        try:
            response = client.send_invoice(op["paypal_invoice_id"], request_id=f"send-{op_id}")
        except PayPalError as exc:
            if exc.ambiguous:
                # Check what actually happened before deciding.
                try:
                    invoice = client.get_invoice(op["paypal_invoice_id"])
                except PayPalError:
                    invoice = None
                if invoice and STATUS_TO_STATE.get(str(invoice.get("status"))) == "SENT":
                    with transaction(conn):
                        _set(conn, op_id, "SENDING", "CREATED", "send_uncertain", exc.message, actor.participant_id)
                    _apply_invoice(conn, op_id, invoice, "send_confirmed_by_lookup", actor.participant_id)
                    return get_operation(conn, project_id, op_id)
            with transaction(conn):
                _set(conn, op_id, "SENDING", "CREATED", "send_failed", exc.message, actor.participant_id, **_error_fields(exc))
            return get_operation(conn, project_id, op_id)
        with transaction(conn):
            _set(conn, op_id, "SENDING", "SENT", "sent", "Invoice sent to the approved client.", actor.participant_id,
                 sent_at=now_iso(), paypal_status="SENT", recipient_view_url=payer_link(response) or op["recipient_view_url"],
                 error_code=None, error_message=None)
    return get_operation(conn, project_id, op_id)


def refresh(conn, project_id: str, op_id: str, actor: Actor, client: PayPalClient) -> OperationDetail:
    """Read the invoice from PayPal and store its current status."""
    op = _maybe_mark_stale(conn, _load(conn, project_id, op_id))
    _require_paypal_operation(op)
    if op["state"] == "UNKNOWN":
        return reconcile(conn, project_id, op_id, client, actor)
    if not op["paypal_invoice_id"]:
        return get_operation(conn, project_id, op_id)
    try:
        invoice = client.get_invoice(op["paypal_invoice_id"])
    except PayPalError as exc:
        raise PayPalCallError(f"Could not read the invoice from PayPal: {exc.message}") from exc
    try:
        _check_invoice_matches(op, invoice)
    except PayPalCallError as exc:
        with transaction(conn):  # keep the last known state; record why PayPal's answer was not used
            _set(conn, op_id, op["state"], op["state"], "sync_rejected", exc.message, actor.participant_id,
                 error_code=exc.code, error_message=exc.message[:500])
        raise
    _apply_invoice(conn, op_id, invoice, "synced", actor.participant_id)
    return get_operation(conn, project_id, op_id)


def cancel(conn, project_id: str, op_id: str, actor: Actor, client: PayPalClient | None) -> OperationDetail:
    """Cancel an invoice. Releases its reservation. Paid invoices cannot be cancelled."""
    _require_invoicer(actor)
    op = _maybe_mark_stale(conn, _load(conn, project_id, op_id))
    _require_paypal_operation(op)
    who = actor.participant_id
    if op["state"] == "AUTHORIZED":
        _transition(conn, op_id, ("AUTHORIZED",), "CANCELLED", "cancelled", "Cancelled before reaching PayPal.", who)
        return get_operation(conn, project_id, op_id)
    if op["state"] in ("PAID", "CANCELLED", "FAILED"):
        raise ConflictError(f"A {op['state']} invoice cannot be cancelled.", code="OPERATION_STATE_CONFLICT")
    if op["state"] in ("CREATING", "SENDING"):
        raise ConflictError("A PayPal call for this invoice is in progress; try again shortly.", code="OPERATION_IN_PROGRESS")
    if client is None:
        raise PayPalUnavailableError("PayPal Sandbox is not configured, so this invoice cannot be cancelled at PayPal.")
    if op["state"] == "UNKNOWN":
        reconcile(conn, project_id, op_id, client, actor)
        op = _load(conn, project_id, op_id)
        if op["state"] == "AUTHORIZED":
            _transition(conn, op_id, ("AUTHORIZED",), "CANCELLED", "cancelled", "Not found at PayPal; cancelled locally.", who)
            return get_operation(conn, project_id, op_id)
    try:
        if op["state"] == "CREATED":
            client.delete_draft(op["paypal_invoice_id"])
            detail = "Draft invoice deleted at PayPal."
        else:  # SENT
            client.cancel_invoice(op["paypal_invoice_id"])
            detail = "Invoice cancelled at PayPal; the client was notified."
    except PayPalError as exc:
        with transaction(conn):
            _set(conn, op_id, op["state"], op["state"], "cancel_failed", exc.message, who, **_error_fields(exc))
        raise PayPalCallError(f"PayPal did not cancel the invoice: {exc.message}") from exc
    with transaction(conn):
        _set(conn, op_id, op["state"], "CANCELLED", "cancelled", detail, who, paypal_status="CANCELLED", last_synced_at=now_iso())
    return get_operation(conn, project_id, op_id)


# ---------------------------------------------------------------- client construction


def api_target(cfg) -> str:
    """Where PayPal calls go, written into the audit trail so test-server records never pass as real ones."""
    host = urlparse(cfg.base_url).netloc
    return f"LOCAL TEST SERVER {host} (not PayPal)" if cfg.is_local_test_server else f"PayPal Sandbox API {host}"


def paypal_status(settings, app_state=None) -> dict:
    """Configuration status for the UI. Never includes secrets."""
    from app.paypal import config as paypal_config

    client = getattr(app_state, "paypal_client", None) if app_state is not None else None
    issue = None if client is not None else paypal_config.problem(settings)
    if issue:
        return {"configured": False, "message": issue, "webhooks_configured": False, "target": None, "api_calls": 0}
    cfg = client.config if client is not None else paypal_config.load(settings)
    where = f"a LOCAL TEST SERVER at {cfg.base_url}, not PayPal" if cfg.is_local_test_server else "the PayPal Sandbox"
    return {
        "configured": True,
        "message": f"Invoices are created in {where}. Sandbox only: no real money moves.",
        "webhooks_configured": bool(cfg.webhook_id),
        "target": "local_test_server" if cfg.is_local_test_server else "sandbox",
        "api_calls": client.http_calls if client is not None else 0,
    }


def check_connection(settings) -> dict:
    """Authenticate against the configured PayPal API with a real request. Used by the CLI only."""
    from app.paypal import config as paypal_config

    try:
        cfg = paypal_config.load(settings)
    except paypal_config.PayPalConfigError as exc:
        return {"configured": False, "message": str(exc)}
    result = {"configured": True, "target": api_target(cfg)}
    try:
        result.update(PayPalClient(cfg).check_connection())
    except PayPalError as exc:
        result.update({"authenticated": False, "message": exc.message, "http_status": exc.status})
    return result


def client_for(app_state, settings) -> PayPalClient:
    """The app's PayPal client (one per process, so the OAuth token cache is shared)."""
    from app.paypal import config as paypal_config

    existing = getattr(app_state, "paypal_client", None)
    if existing is not None:
        return existing
    try:
        cfg = paypal_config.load(settings)
    except paypal_config.PayPalConfigError as exc:
        raise PayPalUnavailableError(str(exc)) from exc
    app_state.paypal_client = PayPalClient(cfg)
    return app_state.paypal_client


# ---------------------------------------------------------------- webhooks

WEBHOOK_HEADERS = ("paypal-auth-algo", "paypal-cert-url", "paypal-transmission-id", "paypal-transmission-sig", "paypal-transmission-time")


class WebhookRejected(AppError):
    status_code = 400
    code = "WEBHOOK_REJECTED"


def handle_webhook(conn, client: PayPalClient, headers: dict[str, str], raw_body: bytes) -> dict:
    """Process a PayPal webhook only after PayPal verifies its signature.

    The event's own status is never trusted: the invoice is re-read from PayPal.
    Each event id is processed once.
    """
    if not client.config.webhook_id:
        raise PayPalUnavailableError("Webhooks are not configured (PAYPAL_WEBHOOK_ID is empty).", code="WEBHOOK_NOT_CONFIGURED")
    if any(not headers.get(h) for h in WEBHOOK_HEADERS):
        raise WebhookRejected("Missing PayPal signature headers.", code="WEBHOOK_SIGNATURE_MISSING")
    try:
        event = json.loads(raw_body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise WebhookRejected("Webhook body is not JSON.") from exc
    event_id = event.get("id") if isinstance(event, dict) else None
    if not isinstance(event_id, str) or not event_id or len(event_id) > 100:
        raise WebhookRejected("Webhook event has no valid id.")
    try:
        verified = client.verify_webhook(headers, event)
    except PayPalError as exc:
        raise PayPalCallError(f"Could not verify the webhook with PayPal: {exc.message}") from exc
    if not verified:
        raise WebhookRejected("PayPal did not verify this webhook signature.", code="WEBHOOK_SIGNATURE_INVALID")

    if conn.execute("SELECT 1 FROM paypal_webhook_events WHERE event_id = ?", (event_id,)).fetchone():
        return {"status": "duplicate", "event_id": event_id}

    event_type = str(event.get("event_type") or "")
    resource = event.get("resource") if isinstance(event.get("resource"), dict) else {}
    invoice_id = resource.get("id") or (resource.get("invoice") or {}).get("id")
    op = None
    outcome = "ignored"
    if event_type.startswith("INVOICING.INVOICE.") and isinstance(invoice_id, str):
        op = conn.execute("SELECT * FROM invoice_operations WHERE paypal_invoice_id = ?", (invoice_id,)).fetchone()
        if op is None:
            outcome = "ignored_unknown_invoice"
        else:
            invoice = client.get_invoice(invoice_id)  # authoritative state, not the event payload
            _check_invoice_matches(op, invoice)
            _apply_invoice(conn, op["id"], invoice, f"webhook:{event_type}")
            outcome = f"synced:{invoice.get('status')}"
    try:
        with transaction(conn):
            conn.execute(
                "INSERT INTO paypal_webhook_events (event_id, event_type, resource_id, operation_id, outcome, received_at)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (event_id, event_type[:100], (invoice_id or "")[:100] or None, op["id"] if op else None, outcome, now_iso()),
            )
    except sqlite3.IntegrityError:
        return {"status": "duplicate", "event_id": event_id}
    return {"status": "processed", "event_id": event_id, "outcome": outcome}
