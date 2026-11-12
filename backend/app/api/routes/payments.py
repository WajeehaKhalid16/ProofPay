"""Invoice requests, gateway decisions, balances, invoices and PayPal Sandbox (Phases 5 and 6).

All project routes require a session for the project. The browser never talks
to PayPal: invoices are created only by the gateway executor, only for
operations the gateway allowed. Decisions are never accepted from the client.
"""

import sqlite3

from fastapi import APIRouter, Depends, Query, Request, status
from pydantic import BaseModel, ConfigDict
from typing import Literal

from app.agents import payment_agent
from app.api.deps import (
    get_braintree_client,
    get_db,
    get_optional_paypal_client,
    get_paypal_client,
    get_provider_factory,
    get_settings_dep,
    project_actor,
)
from app.api.schemas.payments import (
    AgentRequest,
    AgentResponse,
    Balances,
    BraintreeCheck,
    BraintreePayRequest,
    BraintreeStatus,
    DecisionList,
    DecisionOut,
    InvoiceRequest,
    OperationDetail,
    OperationList,
    PayPalStatus,
)
from app.config import Settings
from app.gateway import braintree_executor, executor
from app.gateway import service as gateway
from app.identity.service import Actor

router = APIRouter(tags=["payments"])
P = "/projects/{project_id}/payments"


class Confirm(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirm: Literal[True]


@router.get(f"{P}/balances", response_model=Balances)
def balances(project_id: str, actor: Actor = Depends(project_actor), conn: sqlite3.Connection = Depends(get_db)) -> Balances:
    """Approved amounts, reserved/billed amounts and what remains, from the latest fully approved version."""
    return gateway.balances(conn, project_id)


@router.post(f"{P}/requests", response_model=DecisionOut, status_code=status.HTTP_201_CREATED)
def request_invoice(
    project_id: str, body: InvoiceRequest, actor: Actor = Depends(project_actor), conn: sqlite3.Connection = Depends(get_db)
) -> DecisionOut:
    """Submit an invoice request to the Authorization Gateway. Always records an ALLOW or BLOCK decision."""
    return gateway.request_invoice(conn, project_id, actor, body, source="participant")


@router.get(f"{P}/decisions", response_model=DecisionList)
def decisions(
    project_id: str, limit: int = Query(default=100, ge=1, le=500), version_no: int | None = Query(default=None, ge=1),
    actor: Actor = Depends(project_actor), conn: sqlite3.Connection = Depends(get_db),
) -> DecisionList:
    """Newest first. With `version_no`, only decisions made under that approved version."""
    found = gateway.list_decisions(conn, project_id, limit if version_no is None else 100000)
    if version_no is not None:
        found = [d for d in found if d.version_no == version_no][:limit]
    return DecisionList(decisions=found)


@router.get(f"{P}/decisions/{{decision_id}}", response_model=DecisionOut)
def decision(project_id: str, decision_id: str, actor: Actor = Depends(project_actor), conn: sqlite3.Connection = Depends(get_db)) -> DecisionOut:
    return gateway.get_decision(conn, project_id, decision_id)


@router.get(f"{P}/invoices", response_model=OperationList)
def invoices(project_id: str, actor: Actor = Depends(project_actor), conn: sqlite3.Connection = Depends(get_db)) -> OperationList:
    return OperationList(invoices=gateway.list_operations(conn, project_id))


@router.get(f"{P}/invoices/{{operation_id}}", response_model=OperationDetail)
def invoice(project_id: str, operation_id: str, actor: Actor = Depends(project_actor), conn: sqlite3.Connection = Depends(get_db)) -> OperationDetail:
    return gateway.get_operation(conn, project_id, operation_id)


@router.post(f"{P}/invoices/{{operation_id}}/submit", response_model=OperationDetail)
def submit(
    project_id: str, operation_id: str, body: Confirm, actor: Actor = Depends(project_actor),
    conn: sqlite3.Connection = Depends(get_db), client=Depends(get_paypal_client),
) -> OperationDetail:
    """Create and send the PayPal Sandbox invoice for a gateway-authorized operation (freelancer only)."""
    return executor.create_and_send(conn, project_id, operation_id, actor, client)


@router.post(f"{P}/invoices/{{operation_id}}/refresh", response_model=OperationDetail)
def refresh(
    project_id: str, operation_id: str, actor: Actor = Depends(project_actor),
    conn: sqlite3.Connection = Depends(get_db), client=Depends(get_paypal_client),
) -> OperationDetail:
    """Read the invoice's current status from PayPal (and reconcile an UNKNOWN operation)."""
    return executor.refresh(conn, project_id, operation_id, actor, client)


@router.post(f"{P}/invoices/{{operation_id}}/cancel", response_model=OperationDetail)
def cancel(
    project_id: str, operation_id: str, body: Confirm, actor: Actor = Depends(project_actor),
    conn: sqlite3.Connection = Depends(get_db), client=Depends(get_optional_paypal_client),
) -> OperationDetail:
    """Cancel an invoice and release its reservation (freelancer only). Paid invoices cannot be cancelled.

    An invoice that never reached PayPal can be cancelled without PayPal credentials.
    """
    return executor.cancel(conn, project_id, operation_id, actor, client)


@router.post(f"{P}/agent", response_model=AgentResponse)
def agent(
    project_id: str, body: AgentRequest, actor: Actor = Depends(project_actor), conn: sqlite3.Connection = Depends(get_db),
    provider_factory=Depends(get_provider_factory),
) -> AgentResponse:
    """Ask the restricted Payment Agent. Its only tool submits a request to the gateway."""
    return payment_agent.run(conn, project_id, actor, body.message, provider_factory)


@router.post(f"{P}/invoices/{{operation_id}}/braintree/pay", response_model=OperationDetail)
def braintree_pay(
    project_id: str, operation_id: str, body: BraintreePayRequest, actor: Actor = Depends(project_actor),
    conn: sqlite3.Connection = Depends(get_db), client=Depends(get_braintree_client),
) -> OperationDetail:
    """Pay a gateway-authorized invoice in the Braintree Sandbox (client only, explicit confirmation).

    The amount, currency and order id come from the authorized operation. A blocked request has no
    operation, so it can never reach this endpoint.
    """
    return braintree_executor.pay(conn, project_id, operation_id, actor, client, body.test_card)


@router.post(f"{P}/invoices/{{operation_id}}/braintree/refresh", response_model=OperationDetail)
def braintree_refresh(
    project_id: str, operation_id: str, actor: Actor = Depends(project_actor),
    conn: sqlite3.Connection = Depends(get_db), client=Depends(get_braintree_client),
) -> OperationDetail:
    """Read the transaction's current status from Braintree (and reconcile an uncertain payment)."""
    return braintree_executor.refresh(conn, project_id, operation_id, actor, client)


@router.get(f"{P}/braintree/check", response_model=BraintreeCheck)
def braintree_check(project_id: str, actor: Actor = Depends(project_actor), client=Depends(get_braintree_client)) -> BraintreeCheck:
    """Make one real request to the Braintree Sandbox and report whether the credentials work."""
    return BraintreeCheck(**braintree_executor.check_connection(client))


@router.get("/braintree/status", response_model=BraintreeStatus)
def braintree_status(request: Request, settings: Settings = Depends(get_settings_dep)) -> BraintreeStatus:
    return BraintreeStatus(**braintree_executor.status(settings, request.app.state))


@router.get("/paypal/status", response_model=PayPalStatus)
def paypal_status(request: Request, settings: Settings = Depends(get_settings_dep)) -> PayPalStatus:
    return PayPalStatus(environment="sandbox", **executor.paypal_status(settings, request.app.state))


@router.post("/paypal/webhook")
async def paypal_webhook(request: Request, conn: sqlite3.Connection = Depends(get_db), client=Depends(get_paypal_client)) -> dict:
    """PayPal webhook receiver. Unsigned or unverifiable events are rejected; status is re-read from PayPal."""
    raw = await request.body()
    if len(raw) > 256_000:
        raise executor.WebhookRejected("Webhook body too large.")
    headers = {k.lower(): v for k, v in request.headers.items()}
    return executor.handle_webhook(conn, client, headers, raw)
