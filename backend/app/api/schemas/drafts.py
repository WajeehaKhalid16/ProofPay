from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.api.schemas.common import AmountStr, CurrencyStr, RevisionAllowance, ValidationSummary, text

Deliverable = text(500, required=True)


class MilestoneFields(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: text(200, required=True)
    description: text(2000) = ""
    amount: AmountStr | None = None
    # Optional. If given it must equal the draft currency; milestones always use
    # the draft currency.
    currency: CurrencyStr | None = None


class MilestoneIn(MilestoneFields):
    id: str | None = None  # omit for a new milestone


class MilestoneCreate(MilestoneFields):
    position: Annotated[int, Field(ge=0)] | None = None  # default: append


class MilestoneUpdate(BaseModel):
    """Partial update. Send only the fields to change; amount may be null to clear it."""

    model_config = ConfigDict(extra="forbid")

    name: text(200, required=True) | None = None
    description: text(2000) | None = None
    amount: AmountStr | None = None
    currency: CurrencyStr | None = None


class MilestoneOrder(BaseModel):
    model_config = ConfigDict(extra="forbid")

    milestone_ids: list[str]


class ApplyMilestoneSum(BaseModel):
    """Explicit confirmation that the total should become the milestone sum."""

    model_config = ConfigDict(extra="forbid")

    confirm: Literal[True]


class DraftIn(BaseModel):
    """Full draft content. Saving replaces the stored draft, milestones included.

    Provenance is never taken from the client. A client may name the stored AI
    proposal it loaded (source_proposal_id); the server then compares each saved
    value with that stored proposal to decide what was copied unchanged.
    """

    model_config = ConfigDict(extra="forbid")

    title: text(200) = ""
    scope: text(5000) = ""
    deliverables: Annotated[list[Deliverable], Field(max_length=50)] = []
    currency: CurrencyStr | None = None
    total_amount: AmountStr | None = None
    revision_allowance: RevisionAllowance | None = None
    additional_terms: text(5000) = ""
    milestones: Annotated[list[MilestoneIn], Field(max_length=50)] = []
    source_proposal_id: Annotated[str, Field(max_length=64)] | None = None


class MilestoneOut(BaseModel):
    id: str
    position: int
    name: str
    description: str
    amount: str | None
    currency: str | None


class ProvenanceOut(BaseModel):
    source: Literal["manual", "ai_proposed", "ai_reviewed"]
    proposal_id: str | None


class DraftOut(BaseModel):
    project_id: str
    status: Literal["draft"]
    # Send this back in the If-Match header on every write.
    revision: int
    # Derived by the server: 'ai_assisted' while any value is AI-sourced.
    origin: Literal["manual", "ai_assisted"]
    title: str
    scope: str
    deliverables: list[str]
    currency: str | None
    total_amount: str | None
    revision_allowance: int | None
    additional_terms: str
    milestones: list[MilestoneOut]
    milestone_sum: str | None
    # Keyed by field name, or 'milestones.<id>.<name|description|amount>'.
    provenance: dict[str, ProvenanceOut]
    validation: ValidationSummary
    created_at: str
    updated_at: str
