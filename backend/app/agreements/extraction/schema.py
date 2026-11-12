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


# Constraints sit on the non-null member, so an explicit null from the model is valid.
RawAmount = Annotated[Annotated[str, Field(max_length=40)] | None, BeforeValidator(_amount_to_str)]
RawCount = Annotated[Annotated[int, Field(ge=0, le=100)] | None, BeforeValidator(_reject_bool)]
ShortText = Annotated[str, Field(max_length=5000)] | None


class RawMilestone(BaseModel):
    model_config = ConfigDict(extra="ignore")

    name: Annotated[str, Field(max_length=200)] | None = None
    description: Annotated[str, Field(max_length=2000)] | None = None
    amount: RawAmount = None
    currency: Annotated[str, Field(max_length=10)] | None = None


class RawExtraction(BaseModel):
    model_config = ConfigDict(extra="ignore")

    title: Annotated[str, Field(max_length=200)] | None = None
    scope: ShortText = None
    deliverables: Annotated[list[Annotated[str, Field(max_length=500)]], Field(max_length=50)] = []
    currency: Annotated[str, Field(max_length=10)] | None = None
    total_amount: RawAmount = None
    revision_allowance: RawCount = None
    # Asked for separately because small models extract short, named facts far more reliably than
    # one compound "other terms" field. The service folds both into additional_terms.
    timeline: Annotated[str, Field(max_length=300)] | None = None
    payment_terms: Annotated[str, Field(max_length=500)] | None = None
    additional_terms: ShortText = None
    milestones: Annotated[list[RawMilestone], Field(max_length=50)] = []
    clarifications: Annotated[list[Annotated[str, Field(max_length=500)]], Field(max_length=30)] = []


_TEXT = {"anyOf": [{"type": "string"}, {"type": "null"}]}


def output_json_schema() -> dict:
    """JSON schema handed to the provider to constrain its output format.

    Hand-written rather than generated from RawExtraction, for two reasons:
    - every property is REQUIRED. With optional properties, constrained decoding lets a small model
      skip a field entirely, which is how explicit titles, deliverables and currencies were lost.
    - it is small and flat, and its property order is the order the model writes the fields in.
    RawExtraction stays lenient, so an answer that omits a field is still parsed.
    """
    milestone = {
        "type": "object",
        "properties": {"name": {"type": "string"}, "amount": _TEXT},
        "required": ["name", "amount"],
    }
    properties = {
        "title": _TEXT,
        "deliverables": {"type": "array", "items": {"type": "string"}},
        "scope": _TEXT,
        "currency": _TEXT,
        "total_amount": _TEXT,
        "revision_allowance": {"anyOf": [{"type": "integer"}, {"type": "null"}]},
        "timeline": _TEXT,
        "payment_terms": _TEXT,
        "additional_terms": _TEXT,
        "milestones": {"type": "array", "items": milestone},
        "clarifications": {"type": "array", "items": {"type": "string"}},
    }
    return {"type": "object", "properties": properties, "required": list(properties)}
