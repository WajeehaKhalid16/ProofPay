from typing import Literal

from pydantic import BaseModel

from app.api.schemas.common import IssueOut


class ProposedMilestone(BaseModel):
    name: str | None
    description: str | None
    amount: str | None
    currency: str | None
    # Messages where this amount appears as money. This does NOT verify that the
    # amount belongs to this milestone.
    amount_sources: list[int] = []


class ProposedTerms(BaseModel):
    title: str | None
    scope: str | None
    deliverables: list[str]
    currency: str | None
    total_amount: str | None
    total_sources: list[int] = []
    revision_allowance: int | None
    additional_terms: str | None
    milestones: list[ProposedMilestone]


class ExtractionOut(BaseModel):
    """An untrusted AI proposal. Nothing here is saved to the draft, approved or authorized."""

    kind: Literal["ai_proposal"] = "ai_proposal"
    proposal_id: str
    saved: Literal[False] = False
    requires_human_review: Literal[True] = True
    proposal: ProposedTerms
    issues: list[IssueOut]
    # Fixed statements about what the checks do NOT verify.
    limitations: list[str]
    provider: str
    model: str
    messages_considered: int


class AIStatus(BaseModel):
    configured: bool
    provider: str
    message: str
