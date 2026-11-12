"""Schemas for invoice requests, gateway decisions, balances and invoice operations.

The request carries only what the caller wants. It never carries an agreement
version, a hash, an approval status or an authorization result: the gateway
finds the authoritative version itself.
"""

from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictStr, field_validator

from app.api.schemas.common import text

Id32 = Annotated[StrictStr, Field(pattern=r"^[0-9a-f]{32}$")]
# ASCII digits only; JSON numbers are rejected (StrictStr), so no float ever arrives.
MoneyStr = Annotated[StrictStr, Field(pattern=r"^[0-9]{1,13}(\.[0-9]{1,4})?$")]
CurrencyCode = Annotated[StrictStr, Field(pattern=r"^[A-Z]{3}$")]
IdempotencyKey = Annotated[StrictStr, Field(pattern=r"^[A-Za-z0-9_-]{8,64}$")]

Decision = Literal["ALLOW", "BLOCK"]
OperationState = Literal["AUTHORIZED", "CREATING", "CREATED", "SENDING", "SENT", "PAID", "FAILED", "CANCELLED", "UNKNOWN"]


class InvoiceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    milestone_id: Id32
    amount: MoneyStr
    currency: CurrencyCode
    # The participant who should receive the invoice (must be the approved client).
    payee_participant_id: Id32
    idempotency_key: IdempotencyKey
    description: text(500) = ""

    @field_validator("amount")
    @classmethod
    def _positive(cls, value: str) -> str:
        if Decimal(value) <= 0:
            raise ValueError("amount must be greater than zero")
        return value


class BillingEmailUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    billing_email: Annotated[StrictStr, Field(min_length=6, max_length=254, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")] | None


class Check(BaseModel):
    rule: str
    passed: bool
    detail: str


class OperationOut(BaseModel):
    id: str
    decision_id: str
    version_no: int
    content_hash: str
    milestone_id: str
    milestone_name: str
    amount: str
    currency: str
    recipient_name: str
    recipient_email: str
    description: str
    invoice_number: str
    state: OperationState
    reserves_funds: bool
    paypal_invoice_id: str | None
    paypal_status: str | None
    recipient_view_url: str | None
    error_code: str | None
    error_message: str | None
    attempts: int
    created_at: str
    paypal_created_at: str | None
    sent_at: str | None
    last_synced_at: str | None
    updated_at: str
    # Which provider the operation was sent to: None until "Create & send" (PayPal) or "Pay" (Braintree).
    payment_provider: Literal["paypal", "braintree"] | None = None
    braintree_transaction_id: str | None = None
    braintree_status: str | None = None
    paid_at: str | None = None


class DecisionOut(BaseModel):
    id: str
    project_id: str
    decision: Decision
    reason_code: str
    reason_codes: list[str]
    explanation: str
    milestone_id: str | None
    amount: str | None
    currency: str | None
    payee_participant_id: str | None
    idempotency_key: str
    source: Literal["participant", "payment_agent"]
    requested_by_name: str | None
    version_no: int | None
    content_hash: str | None
    checks: list[Check]
    duplicate_of: str | None
    operation: OperationOut | None
    created_at: str


class DecisionList(BaseModel):
    decisions: list[DecisionOut]


class MilestoneBalance(BaseModel):
    milestone_id: str
    name: str
    approved_amount: str
    reserved_or_billed: str
    remaining: str
    status: Literal["unbilled", "partially_billed", "fully_billed"]


class Balances(BaseModel):
    """Computed from the authoritative (latest fully approved) version and operations."""

    has_approved_version: bool
    version_no: int | None
    content_hash: str | None
    currency: str | None
    approved_total: str | None
    reserved_or_billed: str | None
    remaining: str | None
    client_participant_id: str | None
    client_name: str | None
    recipient_email: str | None
    milestones: list[MilestoneBalance]
    explanation: str


class OperationEventOut(BaseModel):
    from_state: str | None
    to_state: str
    event: str
    detail: str
    actor_name: str | None
    created_at: str


class OperationDetail(OperationOut):
    events: list[OperationEventOut]


class OperationList(BaseModel):
    invoices: list[OperationOut]


class AgentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    message: text(1000, required=True)


class AgentToolCall(BaseModel):
    """The structured request the agent asked the gateway to evaluate."""

    tool: Literal["request_invoice"]
    arguments: dict


class AgentResponse(BaseModel):
    agent_note: str  # model-written text, not a payment confirmation
    tool_call: AgentToolCall | None
    decision: DecisionOut | None
    outcome: str  # written by the server from the gateway decision
    provider: str
    model: str


class BraintreePayRequest(BaseModel):
    """Explicit confirmation by the client. The amount is never accepted from the request."""

    model_config = ConfigDict(extra="forbid")

    confirm: Literal[True]
    # One of Braintree's published Sandbox test payment methods; "declined" demonstrates a decline.
    test_card: Literal["visa", "mastercard", "declined"] = "visa"


class BraintreeStatus(BaseModel):
    environment: Literal["sandbox"]
    configured: bool
    message: str
    api_calls: int = 0  # requests this backend process has sent to Braintree


class BraintreeMerchantAccount(BaseModel):
    id: str
    currency: str | None
    default: bool


class BraintreeCheck(BaseModel):
    configured: bool
    authenticated: bool
    message: str
    merchant_accounts: list[BraintreeMerchantAccount]


class PayPalStatus(BaseModel):
    environment: Literal["sandbox"]
    configured: bool
    message: str
    webhooks_configured: bool
    # "sandbox" = the real PayPal Sandbox; "local_test_server" = a local stand-in, never PayPal.
    target: Literal["sandbox", "local_test_server"] | None = None
    # HTTP requests this backend process has sent to the PayPal API (0 until the first call).
    api_calls: int = 0
