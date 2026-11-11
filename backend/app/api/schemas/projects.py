from pydantic import BaseModel, ConfigDict

from app.api.schemas.common import text


class ProjectCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: text(200, required=True)
    description: text(5000) = ""
    freelancer_name: text(100, required=True)
    client_name: text(100, required=True)


class ProjectOut(BaseModel):
    id: str
    title: str
    description: str
    freelancer_name: str
    client_name: str
    has_draft: bool
    message_count: int
    created_at: str
    updated_at: str


class ProjectList(BaseModel):
    projects: list[ProjectOut]
