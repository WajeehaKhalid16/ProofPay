"""Strict schema for the model's raw answer.

The model's text is parsed with json.loads(parse_float=Decimal) so no amount ever
passes through a binary float, then validated by these Pydantic models. Anything
that does not fit is rejected as invalid AI output.
"""

from decimal import Decimal
from typing import Annotated

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field


def _amount_to_str(value):
    # Models sometimes emit numbers instead of strings. Accept exact numbers
    # (int / Decimal from parse_float=Decimal) and convert them losslessly.
    if isinstance(value, bool):
        raise ValueError("amount must be a string or number")
    if isinstance(value, (int, Decimal)):
        return str(value)
    return value


def _reject_bool(value):
    if isinstance(value, bool):
        raise ValueError("must be a whole number, not true/false")
    return value


RawAmount = Annotated[str | None, BeforeValidator(_amount_to_str), Field(max_length=40)]
RawCount = Annotated[int | None, BeforeValidator(_reject_bool), Field(ge=0, le=100)]
ShortText = Annotated[str | None, Field(max_length=5000)]


class RawMilestone(BaseModel):
    model_config = ConfigDict(extra="ignore")

    name: Annotated[str | None, Field(max_length=200)] = None
    description: Annotated[str | None, Field(max_length=2000)] = None
    amount: RawAmount = None
    currency: Annotated[str | None, Field(max_length=10)] = None


class RawExtraction(BaseModel):
    model_config = ConfigDict(extra="ignore")

    title: Annotated[str | None, Field(max_length=200)] = None
    scope: ShortText = None
    deliverables: Annotated[list[Annotated[str, Field(max_length=500)]], Field(max_length=50)] = []
    currency: Annotated[str | None, Field(max_length=10)] = None
    total_amount: RawAmount = None
    revision_allowance: RawCount = None
    additional_terms: ShortText = None
    milestones: Annotated[list[RawMilestone], Field(max_length=50)] = []
    clarifications: Annotated[list[Annotated[str, Field(max_length=500)]], Field(max_length=30)] = []


def output_json_schema() -> dict:
    """JSON schema handed to the provider to constrain its output format."""
    return RawExtraction.model_json_schema()
