from typing import Literal

from pydantic import BaseModel, ConfigDict

from app.api.schemas.common import text

EvidenceType = Literal["message", "memory", "draft", "version", "approval"]


class AskRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: text(1000, required=True)


class EvidenceRef(BaseModel):
    """A reference the SERVER verified: it exists and belongs to this project."""

    type: EvidenceType
    id: str
    label: str
    excerpt: str
    # True only for frozen versions and approval records.
    authoritative: bool


class RejectedRef(BaseModel):
    type: str
    id: str
    reason: str


class Contradiction(BaseModel):
    message: str
    evidence: list[EvidenceRef]


class ApprovalFact(BaseModel):
    role: Literal["freelancer", "client"]
    participant_name: str
    approved_at: str


class MilestoneFact(BaseModel):
    name: str
    amount: str


class VersionFacts(BaseModel):
    version_no: int
    status: str
    content_hash: str
    title: str
    total_amount: str
    currency: str
    milestones: list[MilestoneFact]
    approvals: list[ApprovalFact]


class DraftFacts(BaseModel):
    revision: int
    total_amount: str | None
    currency: str | None
    note: str


class AgreementRecords(BaseModel):
    """Read from the database by code, never written by the AI."""

    state: str
    approved_version: VersionFacts | None
    latest_version: VersionFacts | None
    draft: DraftFacts | None
    explanation: str


class AssistantAnswer(BaseModel):
    id: str
    question: str
    asked_by_name: str
    kind: Literal["agreement", "general"]
    status: Literal["answered", "abstained"]
    answer: str
    confidence: Literal["supported", "partially_supported", "not_applicable"]
    generated_by: Literal["records", "model", "none"]
    abstention_reason: str | None
    agreement_records: AgreementRecords
    evidence: list[EvidenceRef]
    contradictions: list[Contradiction]
    warnings: list[str]
    rejected_references: list[RejectedRef]
    created_at: str


class AssistantTurns(BaseModel):
    turns: list[AssistantAnswer]


class EvidenceDetail(BaseModel):
    """Evidence re-read from the database at request time."""

    type: EvidenceType
    id: str
    exists: bool
    authoritative: bool
    content: dict


class EvidenceDetails(BaseModel):
    turn_id: str
    evidence: list[EvidenceDetail]
