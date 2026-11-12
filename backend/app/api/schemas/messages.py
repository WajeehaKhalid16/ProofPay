from typing import Literal

from pydantic import BaseModel, ConfigDict

from app.api.schemas.common import text


class MessageCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    content: text(4000, required=True)
    # Optional and never trusted: the author and role come from the session.
    # If sent, it must equal the signed-in participant's role (kept for
    # compatibility with Phase 2 clients).
    role: Literal["freelancer", "client"] | None = None


class MessageOut(BaseModel):
    id: int
    project_id: str
    role: Literal["freelancer", "client", "assistant"]
    # NULL for assistant notes and for messages posted before identities existed.
    participant_id: str | None = None
    author_name: str | None = None
    content: str
    created_at: str


class MessageList(BaseModel):
    messages: list[MessageOut]
    has_more: bool = False
