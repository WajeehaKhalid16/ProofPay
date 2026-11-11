import unicodedata
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, Field, StrictInt, StringConstraints

# Characters that render as nothing: whitespace, control, format (zero-width
# space, joiners, BOM) and combining marks with no base character.
_INVISIBLE_CATEGORIES = {"Zs", "Zl", "Zp", "Cc", "Cf", "Mn", "Me"}


def has_visible_text(value: str) -> bool:
    return any(unicodedata.category(ch) not in _INVISIBLE_CATEGORIES for ch in value)


def _require_visible(value: str) -> str:
    if not has_visible_text(value):
        raise ValueError("must contain visible characters")
    return value


def text(max_length: int, *, required: bool = False):
    base = Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1 if required else 0, max_length=max_length),
    ]
    return Annotated[base, AfterValidator(_require_visible)] if required else base


# Amounts are accepted only as JSON strings (for example "250.00"). JSON numbers
# are rejected so no value ever passes through a binary float.
AmountStr = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=20)]
CurrencyStr = Annotated[str, StringConstraints(strip_whitespace=True, max_length=3)]
# StrictInt: rejects booleans, floats and numeric strings.
RevisionAllowance = Annotated[StrictInt, Field(ge=0, le=100)]


class IssueOut(BaseModel):
    code: str
    message: str
    field: str | None = None
    # 'check' = produced by deterministic code; 'model' = text written by the AI.
    source: Literal["check", "model"] = "check"


class ValidationSummary(BaseModel):
    is_complete: bool
    issues: list[IssueOut]
