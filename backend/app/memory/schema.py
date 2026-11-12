"""Strict schema for the model's memory-extraction answer.

Any object that does not fit (unknown keys, wrong types, unknown categories)
makes the whole answer invalid: it fails with AI_INVALID_OUTPUT rather than
being partly accepted.
"""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictInt

from app.api.schemas.memory import Category


class RawMemory(BaseModel):
    model_config = ConfigDict(extra="forbid")

    category: Category
    statement: Annotated[str, Field(min_length=1, max_length=500)]
    basis: Literal["direct", "inferred"]
    source_message_ids: Annotated[list[StrictInt], Field(min_length=1, max_length=5)]
    evidence_quote: Annotated[str, Field(min_length=1, max_length=500)]
    supersedes_memory_id: Annotated[str, Field(max_length=64)] | None = None


class RawMemoryBatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    memories: Annotated[list[RawMemory], Field(max_length=30)]


def output_json_schema() -> dict:
    return RawMemoryBatch.model_json_schema()
