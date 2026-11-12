from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

Category = Literal[
    "preference", "requirement", "decision_mentioned", "open_question", "constraint", "financial_discussion", "context"
]
MemoryStatus = Literal["candidate", "active", "rejected", "duplicate", "superseded"]

AUTHORITY_NOTE = (
    "Conversation memory. Not an agreement term, not an approval and not payment authority. "
    "Only a frozen version approved by both parties is authoritative."
)


class MemorySourceOut(BaseModel):
    message_id: int
    excerpt: str
    stated_by_role: Literal["freelancer", "client"]
    stated_by_name: str | None


class MemoryOut(BaseModel):
    id: str
    category: Category
    statement: str
    basis: Literal["direct", "inferred"]
    status: MemoryStatus
    sources: list[MemorySourceOut]
    supersedes_id: str | None
    superseded_by_id: str | None
    duplicate_of_id: str | None
    extraction_id: str
    created_at: str
    updated_at: str
    authority_note: str = AUTHORITY_NOTE


class MemoryList(BaseModel):
    memories: list[MemoryOut]


class RejectedCandidate(BaseModel):
    statement: str
    reason: str


class MemoryExtractionOut(BaseModel):
    """Candidates proposed by the AI and checked by the server. Not yet accepted."""

    extraction_id: str
    candidates: list[MemoryOut]
    rejected: list[RejectedCandidate]
    messages_considered: int
    provider: str
    model: str
    limitations: list[str]


class MemoryReview(BaseModel):
    model_config = ConfigDict(extra="forbid")

    accept: Annotated[list[str], Field(max_length=100)] = []
    reject: Annotated[list[str], Field(max_length=100)] = []


class MemoryEventOut(BaseModel):
    memory_id: str
    event: str
    actor_name: str | None
    detail: str
    created_at: str


class MemoryHistory(BaseModel):
    memory: MemoryOut
    chain: list[MemoryOut]  # oldest -> newest along supersedes links
    events: list[MemoryEventOut]


class ScoredMemory(BaseModel):
    memory: MemoryOut
    score: float


class MemorySearch(BaseModel):
    query: str
    results: list[ScoredMemory]
