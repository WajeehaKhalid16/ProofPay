from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

VersionStatus = Literal["awaiting_approvals", "partially_approved", "fully_approved", "superseded"]


class FreezeRequest(BaseModel):
    """Explicit confirmation that freezing creates a new, non-editable version."""

    model_config = ConfigDict(extra="forbid")

    confirm: Literal[True]


class ApproveRequest(BaseModel):
    """Approve exactly the version the person was shown.

    content_hash must equal the stored hash of that version; it is compared,
    never trusted or stored as-is.
    """

    model_config = ConfigDict(extra="forbid")

    confirm: Literal[True]
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")


class ApprovalOut(BaseModel):
    id: str
    version_no: int
    participant_id: str
    participant_name: str
    role: Literal["freelancer", "client"]
    content_hash: str
    created_at: str


class VersionSummary(BaseModel):
    version_no: int
    content_hash: str
    previous_hash: str
    status: VersionStatus
    approved_roles: list[Literal["freelancer", "client"]]
    is_latest: bool
    frozen_by_name: str
    frozen_from_draft_revision: int
    total_amount: str | None
    currency: str | None
    created_at: str


class VersionDetail(VersionSummary):
    snapshot: dict
    canonical_json: str
    approvals: list[ApprovalOut]
    can_approve: bool
    approve_blocked_reason: str | None


class VersionList(BaseModel):
    versions: list[VersionSummary]


class ApprovalList(BaseModel):
    approvals: list[ApprovalOut]


class AgreementStatus(BaseModel):
    state: Literal["draft_only", "awaiting_approvals", "partially_approved", "fully_approved"]
    latest_version_no: int | None
    latest_version_status: VersionStatus | None
    latest_approved_version_no: int | None
    draft_revision: int | None
    draft_differs_from_latest_version: bool | None
    explanation: str


class ChainProblem(BaseModel):
    version_no: int | None
    code: str
    message: str


class ChainVerification(BaseModel):
    status: Literal["verified", "invalid", "empty"]
    versions_checked: int
    head_hash: str | None
    problems: list[ChainProblem]
    explanation: str
