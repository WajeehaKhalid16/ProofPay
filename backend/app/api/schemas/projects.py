from typing import Literal

from pydantic import BaseModel, ConfigDict

from app.api.schemas.common import text


class ProjectCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: text(200, required=True)
    description: text(5000) = ""
    freelancer_name: text(100, required=True)
    client_name: text(100, required=True)


class ParticipantOut(BaseModel):
    id: str
    role: Literal["freelancer", "client"]
    display_name: str
    can_sign_in: bool
    # Invoice email, set only by the participant themself. Visible to project members.
    billing_email: str | None = None


class ProjectOut(BaseModel):
    id: str
    title: str
    description: str
    freelancer_name: str
    client_name: str
    participants: list[ParticipantOut]
    has_draft: bool
    message_count: int
    created_at: str
    updated_at: str


class ProjectCreated(BaseModel):
    """Returned once, at creation. The access keys are never shown again."""

    project: ProjectOut
    access_keys: dict[Literal["freelancer", "client"], str]
    notice: str


class ProjectList(BaseModel):
    projects: list[ProjectOut]


class SignInRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    access_key: text(200, required=True)


class SessionOut(BaseModel):
    participant: ParticipantOut
    project_id: str
    project_title: str
    expires_at: str | None = None


class SignInOut(SessionOut):
    token: str
