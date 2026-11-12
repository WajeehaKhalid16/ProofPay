from typing import Literal

from pydantic import BaseModel

from app.api.schemas.payments import DecisionOut, OperationEventOut
from app.api.schemas.versions import ApprovalOut, ChainVerification

EventSource = Literal["project", "identity", "draft", "agreement", "approval", "gateway", "invoice", "paypal_webhook", "memory"]


class TimelineRefs(BaseModel):
    version_no: int | None = None
    decision_id: str | None = None
    operation_id: str | None = None
    memory_id: str | None = None


class TimelineEvent(BaseModel):
    id: str  # "<source>:<record id>", stable
    at: str
    source: EventSource
    type: str
    title: str
    detail: str
    actor_name: str | None
    actor_role: Literal["freelancer", "client"] | None
    # True for records that carry authority or are append-only system records
    # (versions, approvals, gateway decisions, invoice operation events).
    authoritative: bool
    refs: TimelineRefs


class Timeline(BaseModel):
    events: list[TimelineEvent]
    total: int
    offset: int
    limit: int
    next_offset: int | None
    # Computed when requested, from the stored versions. Not a stored event.
    verification: ChainVerification
    limitations: list[str]


class VersionRef(BaseModel):
    version_no: int
    content_hash: str
    previous_hash: str
    created_at: str
    status: str
    is_latest_frozen: bool
    is_latest_fully_approved: bool
    approvals: list[ApprovalOut]


class AgreementCondition(BaseModel):
    """The approved terms the gateway compared the request against."""

    currency: str
    total_amount: str
    milestone_id: str | None
    milestone_name: str | None
    milestone_amount: str | None
    client_name: str
    client_participant_id: str
    recipient_email: str | None


class Reservation(BaseModel):
    amount: str
    currency: str
    active: bool
    state: str
    explanation: str


class PayPalView(BaseModel):
    invoice_id: str | None
    status: str | None
    link: str | None
    last_synced_at: str | None
    # 'paypal' when the status was read from PayPal; 'local' for ProofPay's own state.
    status_source: Literal["paypal", "local"]
    # Which API the invoice was created at, as recorded when the call was made, for example
    # "PayPal Sandbox API api-m.sandbox.paypal.com" or "LOCAL TEST SERVER 127.0.0.1:11600 (not PayPal)".
    api_target: str | None = None


class BraintreeAttempt(BaseModel):
    kind: Literal["sale", "lookup", "reconcile"]
    success: bool
    transaction_id: str | None
    status: str | None
    amount: str | None
    currency: str | None
    merchant_account_id: str | None
    order_id: str | None
    card_type: str | None
    card_last4: str | None
    processor_response_code: str | None
    processor_response_text: str | None
    message: str
    provider_created_at: str | None
    created_at: str


class BraintreeView(BaseModel):
    provider: Literal["Braintree Sandbox"] = "Braintree Sandbox"
    transaction_id: str | None
    status: str | None
    paid_at: str | None
    last_synced_at: str | None
    # Every recorded answer from Braintree for this operation, oldest first.
    attempts: list[BraintreeAttempt]


class DecisionAudit(BaseModel):
    decision: DecisionOut
    version: VersionRef | None
    condition: AgreementCondition | None
    reservation: Reservation | None
    paypal: PayPalView | None
    braintree: BraintreeView | None = None
    operation_events: list[OperationEventOut]
