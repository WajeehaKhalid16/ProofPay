"""Restricted Payment Agent (Phase 5).

The agent is an interface, not an authority. Its only payment tool is
request_invoice, which submits a structured request to the deterministic
Authorization Gateway and returns the gateway's decision. The agent:
- cannot call PayPal (this module does not import app.paypal or the executor);
- cannot create, approve or change agreements, approvals, drafts or invoices;
- cannot supply a decision: its output schema has no such field, and any extra
  field makes the output invalid;
- gets read-only context: the approved milestones, balances and invoice states.
Every field it proposes is re-validated by the InvoiceRequest schema and then
by the gateway. The outcome text shown to the user is written by the server
from the gateway decision, never by the model.
"""

import json
import sqlite3
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.agents.prompts.payment_agent import SYSTEM_PROMPT, build_user_prompt
from app.agents.providers import ProviderNotConfigured, ProviderUnavailable
from app.api.schemas.payments import AgentResponse, AgentToolCall, InvoiceRequest
from app.db.helpers import new_id
from app.errors import ServiceUnavailableError, UpstreamError
from app.gateway import service as gateway
from app.identity.service import Actor


class _ProposedRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    milestone_id: str = Field(max_length=64)
    amount: str = Field(max_length=40)
    currency: str = Field(max_length=10)
    payee_participant_id: str = Field(max_length=64)
    description: str = Field(default="", max_length=500)


class AgentOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["request_invoice", "reply_only"]
    note: str = Field(min_length=1, max_length=1000)
    request: _ProposedRequest | None = None


def _context(conn: sqlite3.Connection, project_id: str) -> str:
    b = gateway.balances(conn, project_id)
    lines = [b.explanation]
    if b.has_approved_version:
        lines.append(f"Approved version: {b.version_no}. Currency: {b.currency}. Approved total: {b.approved_total}. "
                     f"Remaining: {b.remaining}.")
        lines.append(f"Client participant id (the only valid payee): {b.client_participant_id} ({b.client_name}).")
        for m in b.milestones:
            lines.append(f"- milestone_id {m.milestone_id}: '{m.name}', approved {m.approved_amount}, remaining {m.remaining} ({m.status})")
    for op in gateway.list_operations(conn, project_id)[:10]:
        lines.append(f"Existing invoice for '{op.milestone_name}': {op.amount} {op.currency}, state {op.state}.")
    return "\n".join(lines)


def outcome_text(decision) -> str:
    if decision.decision == "ALLOW":
        return (
            f"The gateway ALLOWED this request under agreement version {decision.version_no}: {decision.amount} {decision.currency} "
            "is reserved. No invoice exists at PayPal yet; the freelancer must click 'Create & send' to issue it."
        )
    return f"The gateway BLOCKED this request ({decision.reason_code}): {decision.explanation}"


def run(conn: sqlite3.Connection, project_id: str, actor: Actor, message: str, provider_factory) -> AgentResponse:
    try:
        provider = provider_factory()
    except ProviderNotConfigured as exc:
        raise ServiceUnavailableError(str(exc), code="AI_NOT_CONFIGURED") from exc
    try:
        raw = provider.generate_json(SYSTEM_PROMPT, build_user_prompt(_context(conn, project_id), message), AgentOutput.model_json_schema())
    except ProviderUnavailable as exc:
        raise ServiceUnavailableError(str(exc), code="AI_UNAVAILABLE") from exc
    try:
        out = AgentOutput.model_validate(json.loads(raw))
    except (json.JSONDecodeError, TypeError, ValidationError) as exc:
        raise UpstreamError("The payment agent returned invalid output; nothing was requested.", code="AI_INVALID_OUTPUT") from exc

    if out.action != "request_invoice" or out.request is None:
        return AgentResponse(agent_note=out.note, tool_call=None, decision=None,
                             outcome="No invoice was requested.", provider=provider.name, model=provider.model)

    # The idempotency key comes from the server, one per agent turn.
    arguments = {**out.request.model_dump(), "idempotency_key": f"agent-{new_id()[:24]}"}
    tool_call = AgentToolCall(tool="request_invoice", arguments=arguments)
    try:
        request = InvoiceRequest.model_validate(arguments)
    except ValidationError as exc:
        problems = "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors())
        decision = gateway.record_invalid_request(conn, project_id, actor, arguments, "payment_agent", problems)
    else:
        decision = gateway.request_invoice(conn, project_id, actor, request, source="payment_agent")
    return AgentResponse(agent_note=out.note, tool_call=tool_call, decision=decision,
                         outcome=outcome_text(decision), provider=provider.name, model=provider.model)
