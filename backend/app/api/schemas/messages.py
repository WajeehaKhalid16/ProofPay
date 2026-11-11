from typing import Literal

from pydantic import BaseModel, ConfigDict

from app.api.schemas.common import text


class MessageCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # People post as freelancer or client. 'assistant' messages are written only
    # by the backend itself, so AI messages cannot be forged through the API.
    role: Literal["freelancer", "client"]
    content: text(4000, required=True)


class MessageOut(BaseModel):
    id: int
    project_id: str
    role: Literal["freelancer", "client", "assistant"]
    content: str
    created_at: str


class MessageList(BaseModel):
    messages: list[MessageOut]
