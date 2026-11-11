"""Completeness and consistency checks for agreement terms.

These checks never block saving a draft (a draft must stay editable). They
report every reason the terms are not yet a complete, consistent agreement,
so incomplete terms can never silently pass as valid.
"""

from dataclasses import dataclass
from decimal import Decimal

from app.agreements.validation.money import format_amount, precision_ok, sum_amounts


@dataclass(frozen=True)
class Issue:
    code: str
    message: str
    field: str | None = None

    def as_dict(self) -> dict:
        return {"code": self.code, "message": self.message, "field": self.field}


@dataclass
class MilestoneTerms:
    name: str | None
    amount: Decimal | None


@dataclass
class Terms:
    title: str
    scope: str
    deliverables: list[str]
    currency: str | None
    total_amount: Decimal | None
    milestones: list[MilestoneTerms]


def check_terms(terms: Terms) -> list[Issue]:
    issues: list[Issue] = []
    cur = terms.currency

    if not terms.title.strip():
        issues.append(Issue("TITLE_MISSING", "Add a project title.", "title"))
    if not terms.scope.strip():
        issues.append(Issue("SCOPE_MISSING", "Describe the scope of work.", "scope"))
    if not terms.deliverables:
        issues.append(Issue("DELIVERABLES_MISSING", "List at least one deliverable.", "deliverables"))
    if cur is None:
        issues.append(Issue("CURRENCY_MISSING", "Choose the agreement currency.", "currency"))
    if terms.total_amount is None:
        issues.append(Issue("TOTAL_MISSING", "Set the total agreement amount.", "total_amount"))
    if not terms.milestones:
        issues.append(Issue("MILESTONES_MISSING", "Add at least one milestone.", "milestones"))

    if terms.total_amount is not None and not precision_ok(terms.total_amount, cur):
        issues.append(
            Issue("AMOUNT_PRECISION_INVALID", f"The total has more decimal places than {cur or 'allowed'} permits.", "total_amount")
        )

    amounts: list[Decimal] = []
    for i, m in enumerate(terms.milestones):
        if m.amount is not None and not precision_ok(m.amount, cur):
            issues.append(
                Issue(
                    "AMOUNT_PRECISION_INVALID",
                    f"Milestone {i + 1} has more decimal places than {cur or 'allowed'} permits.",
                    f"milestones.{i}.amount",
                )
            )
        label = f"Milestone {i + 1}"
        if not (m.name or "").strip():
            issues.append(Issue("MILESTONE_NAME_MISSING", f"{label} needs a name.", f"milestones.{i}.name"))
        if m.amount is None:
            issues.append(Issue("MILESTONE_AMOUNT_MISSING", f"{label} has no amount.", f"milestones.{i}.amount"))
            continue
        amounts.append(m.amount)
        if terms.total_amount is not None and m.amount > terms.total_amount:
            issues.append(
                Issue(
                    "MILESTONE_EXCEEDS_TOTAL",
                    f"{label} ({format_amount(m.amount, cur)}) is more than the total "
                    f"({format_amount(terms.total_amount, cur)}).",
                    f"milestones.{i}.amount",
                )
            )

    all_amounts_known = terms.milestones and len(amounts) == len(terms.milestones)
    if all_amounts_known and terms.total_amount is not None:
        milestone_sum = sum_amounts(amounts)
        if milestone_sum != terms.total_amount:
            issues.append(
                Issue(
                    "MILESTONE_SUM_MISMATCH",
                    f"Milestones add up to {format_amount(milestone_sum, cur)}, "
                    f"but the total is {format_amount(terms.total_amount, cur)}.",
                    "total_amount",
                )
            )
    return issues
