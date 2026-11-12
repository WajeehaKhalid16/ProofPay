"""AI-assisted proposal of agreement terms.

Pipeline:
1. Read the conversation from the database (the AI provider never touches it).
2. Ask the provider for JSON constrained to the RawExtraction schema.
3. Parse with Decimal for numbers and validate with Pydantic. Invalid output is
   an error, never a partial success.
4. Re-check values in code against the people's messages (message text only;
   message ids are never treated as evidence): currency, money amounts,
   competing prices, revision counts, totals.
5. Store the checked proposal (so the server can later tell which saved values
   were copied from it) and return it with issues and limitations. Nothing is
   saved to the draft, nothing is approved, and no payment is authorized.

These checks reduce some fabrication risks. They do not prevent hallucination.
"""

import json
import logging
import re
import sqlite3
from decimal import Decimal

from pydantic import ValidationError

from app.agents.prompts.extraction import SYSTEM_PROMPT, build_user_prompt
from app.agents.providers import LLMProvider, ProviderNotConfigured, ProviderUnavailable
from app.agreements.extraction.checks import ConversationFacts, analyse, competing_prices, currency_evidence, money_sources
from app.agreements.extraction.schema import RawExtraction, output_json_schema
from app.agreements.validation import (
    MilestoneTerms,
    MoneyError,
    Terms,
    check_terms,
    format_amount,
    normalize_currency,
    parse_amount,
)
from app.api.schemas.common import IssueOut
from app.api.schemas.extraction import ExtractionOut, ProposedMilestone, ProposedTerms
from app.conversations.messages import add_message, list_messages
from app.db import transaction
from app.db.helpers import new_id, now_iso
from app.errors import InvalidInputError, ServiceUnavailableError, UpstreamError

logger = logging.getLogger("proofpay.extraction")

ROLE_LABEL = {"freelancer": "Freelancer", "client": "Client", "assistant": "AI assistant"}

LIMITATIONS = [
    "Every value is an AI proposal and needs human review before it is saved.",
    "Kept amounts were found written as money in the conversation. ProofPay does not verify which milestone "
    "or total each amount belongs to, or that it is the latest agreed value.",
    "Scope, deliverables, timeline, payment terms and other terms are written by the AI. ProofPay only checks "
    "that their words and numbers appear in the conversation, not that the meaning is right. The title, "
    "milestone names and descriptions are not checked.",
    "Questions marked as written by the AI come from the model, not from ProofPay's checks.",
]

# ---------------------------------------------------------------- wording checks
# A cheap guard against invented text: a proposed phrase is kept only if enough of its meaningful
# words, and all of its numbers, are written somewhere in the people's messages. It compares
# wording, not meaning.

_WORD_RE = re.compile(r"[a-z]+|[0-9]+(?:\.[0-9]+)?")
_FILLER = {
    "the", "and", "for", "with", "that", "this", "will", "from", "have", "has", "are", "was", "were", "been", "being",
    "all", "any", "each", "after", "before", "when", "then", "than", "into", "onto", "upon", "within", "per", "not",
    "project", "agreement", "terms", "work", "made", "make", "must", "shall", "should", "can", "may", "its", "their",
}
_NUMBER_WORDS = {"one": "1", "two": "2", "three": "3", "four": "4", "five": "5", "six": "6", "seven": "7", "eight": "8",
                 "nine": "9", "ten": "10", "eleven": "11", "twelve": "12", "fourteen": "14", "thirty": "30"}


def _stem(word: str) -> str:
    return word if word[0].isdigit() else word[:4]


def conversation_vocabulary(texts: list[str]) -> set[str]:
    """Stems and numbers written by the people (number words count as their digits)."""
    vocab: set[str] = set()
    for text in texts:
        for w in _WORD_RE.findall(text.lower()):
            vocab.add(_stem(w))
            if w in _NUMBER_WORDS:
                vocab.add(_NUMBER_WORDS[w])
    return vocab


def is_grounded(text: str, vocab: set[str], min_share: float = 0.6) -> bool:
    """True when every number and most meaningful words of `text` appear in the conversation."""
    words = _WORD_RE.findall(text.lower())
    numbers = [w for w in words if w[0].isdigit()]
    if any(n not in vocab and n.rstrip("0").rstrip(".") not in vocab for n in numbers):
        return False
    meaningful = [w for w in words if not w[0].isdigit() and len(w) >= 3 and w not in _FILLER]
    if not meaningful:
        return bool(numbers)
    found = sum(1 for w in meaningful if _stem(w) in vocab or _NUMBER_WORDS.get(w) in vocab)
    return found / len(meaningful) >= min_share


# Questions from the model are dropped when they ask about something the proposal already holds.
_QUESTION_TOPICS = {
    "total": r"\b(amount|price|total|cost|budget|fee|pay(?:ment)? amount|how much)\b",
    "currency": r"\bcurrenc",
    "revisions": r"\brevision",
    "deliverables": r"\b(deliverable|pages?|screens?|features?|items?)\b",
    "timeline": r"\b(timeline|deadline|duration|completion|complete[d]?|days?|weeks?|when .* (due|finish)|how long)\b",
    "payment_terms": r"\b(payment (terms?|schedule|condition)|when .* pa(y|id)|paid)\b",
    "title": r"\b(title|project name)\b",
    "scope": r"\bscope\b",
}


def _people_messages(messages) -> list:
    # Earlier assistant notes are excluded: the proposal must rest on what the
    # two people said, not on the AI's own previous output.
    return [m for m in messages if m.role != "assistant"]


def _transcript(messages) -> str:
    """Prompt text for the model. Includes message numbers so the model can refer
    to them; these numbers are never used as evidence for amounts."""
    return "\n".join(f"[{m.id}] {ROLE_LABEL[m.role]}: {m.content}" for m in _people_messages(messages))


def parse_model_output(raw: str) -> RawExtraction:
    try:
        data = json.loads(raw, parse_float=Decimal)
    except (json.JSONDecodeError, TypeError) as exc:
        raise UpstreamError("The AI returned text that is not valid JSON.", code="AI_INVALID_OUTPUT") from exc
    if not isinstance(data, dict):
        raise UpstreamError("The AI returned JSON in an unexpected shape.", code="AI_INVALID_OUTPUT")
    try:
        return RawExtraction.model_validate(data)
    except ValidationError as exc:
        raise UpstreamError(
            f"The AI output did not match the required schema ({exc.error_count()} problem(s)).",
            code="AI_INVALID_OUTPUT",
        ) from exc


def _clean(text: str | None) -> str | None:
    if text is None:
        return None
    text = text.strip()
    return text or None


def _fmt_ids(ids: list[int]) -> str:
    return ", ".join(f"#{i}" for i in ids)


def review_proposal(
    raw: RawExtraction, facts: ConversationFacts, conversation: list[str] | None = None
) -> tuple[ProposedTerms, list[IssueOut]]:
    """Deterministically check an AI proposal against conversation facts.

    `conversation` is the text of the people's messages. When given, proposed wording that does not
    appear in it is removed, and facts the checks themselves found (a single stated currency or
    revision count) fill a gap the model left.
    """
    issues: list[IssueOut] = []
    vocab = conversation_vocabulary(conversation) if conversation else None

    def flag(code: str, message: str, field: str | None = None, source: str = "check") -> None:
        issues.append(IssueOut(code=code, message=message, field=field, source=source))

    # ---- currency
    currency: str | None = None
    raw_currency = _clean(raw.currency)
    if raw_currency:
        try:
            currency = normalize_currency(raw_currency)
        except MoneyError:
            flag("CURRENCY_INVALID", f"The AI proposed an unsupported currency '{raw_currency}'. Choose one.", "currency")
        if currency:
            evidence = currency_evidence(currency, facts)
            if evidence == "absent":
                flag("CURRENCY_NOT_IN_CONVERSATION", f"No amount in the conversation is written in {currency}. Confirm the currency.", "currency")
                currency = None
            elif evidence == "symbol":
                flag("CURRENCY_ASSUMED", f"{currency} was inferred from a symbol or word such as '$' or 'dollars'. Confirm it.", "currency")
    elif vocab is not None:
        # The model left the currency empty. If the people wrote exactly one currency code with an
        # amount, that is a fact from the conversation, not a guess.
        stated_codes = {c for m in facts.money if m.explicit_currency and len(m.currencies) == 1 for c in m.currencies}
        if len(stated_codes) == 1:
            currency = next(iter(stated_codes))
            flag("CURRENCY_FROM_CONVERSATION", f"The AI left the currency empty. ProofPay found {currency} written with an amount in the conversation and filled it in. Confirm it.", "currency")

    if facts.shorthand and (raw.total_amount is not None or any(m.amount is not None for m in raw.milestones)):
        examples = ", ".join(sorted({s for s, _ in facts.shorthand})[:3])
        flag(
            "AMOUNT_SHORTHAND_IN_CONVERSATION",
            f"The conversation uses shorthand amounts ({examples}). These are never matched automatically; enter the full amount yourself.",
            "total_amount",
        )

    # ---- amounts: kept only if written as money somewhere
    def matched(value: str | None, field: str, label: str) -> tuple[Decimal | None, list[int]]:
        value = _clean(value)
        if value is None:
            return None, []
        try:
            amount = parse_amount(value, currency)
        except MoneyError as exc:
            flag("AMOUNT_INVALID", f"{label}: {exc}", field)
            return None, []
        sources = money_sources(amount, facts)
        if not sources:
            flag(
                "AMOUNT_NOT_IN_CONVERSATION",
                f"{label}: the AI proposed {value}, which is not written as money in the conversation. It was removed.",
                field,
            )
            return None, []
        return amount, sources

    total, total_sources = matched(raw.total_amount, "total_amount", "Total")

    milestones: list[ProposedMilestone] = []
    milestone_terms: list[MilestoneTerms] = []
    for i, m in enumerate(raw.milestones):
        label = f"Milestone {i + 1}"
        m_currency = _clean(m.currency)
        if m_currency:
            if currency and m_currency.upper() != currency:
                flag("CURRENCY_INCONSISTENT", f"{label} uses {m_currency.upper()}, but the agreement uses {currency}.", f"milestones.{i}.currency")
            elif not currency:
                flag("CURRENCY_INCONSISTENT", f"{label} was proposed in {m_currency.upper()}, but no agreement currency was kept. Confirm the currency.", f"milestones.{i}.currency")
        amount, sources = matched(m.amount, f"milestones.{i}.amount", label)
        milestones.append(
            ProposedMilestone(
                name=_clean(m.name),
                description=_clean(m.description),
                amount=format_amount(amount, currency),
                currency=currency,
                amount_sources=sources,
            )
        )
        milestone_terms.append(MilestoneTerms(name=_clean(m.name), amount=amount))

    # ---- no payment stage proposed: one milestone for the whole total is the only reading that adds
    # nothing to what was written. It is labelled, and a person can split it.
    other_prices = {m.value for m in facts.money if (m.currencies or m.total_like) and not m.per_unit} - ({total} if total is not None else set())
    if not milestones and total is not None and vocab is not None and not other_prices:
        milestones.append(ProposedMilestone(name="Full payment", description=None, amount=format_amount(total, currency),
                                            currency=currency, amount_sources=total_sources))
        milestone_terms.append(MilestoneTerms(name="Full payment", amount=total))
        flag("MILESTONE_FROM_TOTAL", "The AI listed no payment stages. ProofPay proposed a single milestone for the whole total. Split or rename it if payment is staged.", "milestones")

    # ---- competing / superseded prices
    milestone_amounts = [t.amount for t in milestone_terms if t.amount is not None]
    competing, later = competing_prices(facts, total, total_sources, milestone_amounts)
    if later:
        values = ", ".join(f"{m.value} (message #{m.message_id})" for m in later)
        flag(
            "POSSIBLY_SUPERSEDED_PRICE",
            f"Amounts written after the proposed total may replace it: {values}. Confirm which price is current.",
            "total_amount",
        )
    elif competing:
        values = ", ".join(f"{m.value} (message #{m.message_id})" for m in competing)
        flag("COMPETING_PRICES", f"The conversation mentions other amounts that could be the price: {values}. Confirm the total.", "total_amount")

    # ---- revision allowance: must be a count stated in the conversation
    revision_allowance = raw.revision_allowance
    stated = sorted({c for c, _ in facts.revisions})
    if revision_allowance is not None and revision_allowance not in stated:
        flag(
            "REVISIONS_NOT_IN_CONVERSATION",
            f"The AI proposed {revision_allowance} revision(s), but no such revision count is written in the conversation. It was removed.",
            "revision_allowance",
        )
        revision_allowance = None
    if revision_allowance is None and raw.revision_allowance is None and vocab is not None and len(stated) == 1:
        revision_allowance = stated[0]
        flag("REVISIONS_FROM_CONVERSATION", f"The AI left the revision count empty. ProofPay found {stated[0]} revision round(s) written in the conversation and filled it in. Confirm it.", "revision_allowance")
    if len(stated) > 1:
        flag("REVISIONS_CONFLICT", f"The conversation mentions different revision counts ({', '.join(map(str, stated))}). Confirm which applies.", "revision_allowance")

    # ---- wording: keep text only if it is written in the conversation
    def worded(value: str | None, field: str, label: str, min_share: float = 0.6) -> str | None:
        value = _clean(value)
        if value is None or vocab is None or is_grounded(value, vocab, min_share):
            return value
        flag("TEXT_NOT_IN_CONVERSATION", f"{label}: the AI wrote \u201c{value[:120]}\u201d, which is not written in the conversation. It was removed.", field)
        return None

    title = _clean(raw.title)  # a title is a summary label, so its wording is not required to match
    scope = worded(raw.scope, "scope", "Scope", 0.5)
    deliverables = []
    for d in raw.deliverables:
        kept = worded(d, "deliverables", "Deliverable")
        if kept and kept.lower() not in {x.lower() for x in deliverables}:
            deliverables.append(kept)
    timeline = worded(raw.timeline, "additional_terms", "Timeline")
    payment_terms = worded(raw.payment_terms, "additional_terms", "Payment terms")
    other_terms = worded(raw.additional_terms, "additional_terms", "Other terms")
    # The agreement has one free-text terms field; timeline and payment condition are stored there, labelled.
    term_lines = [f"Timeline: {timeline}" if timeline else None, f"Payment: {payment_terms}" if payment_terms else None]
    if other_terms and other_terms not in (timeline, payment_terms):
        term_lines.append(other_terms)
    additional_terms = "\n".join(line for line in term_lines if line) or None

    proposal = ProposedTerms(
        title=title,
        scope=scope,
        deliverables=deliverables,
        currency=currency,
        total_amount=format_amount(total, currency),
        total_sources=total_sources,
        revision_allowance=revision_allowance,
        additional_terms=additional_terms,
        milestones=milestones,
    )

    for rule_issue in check_terms(
        Terms(
            title=proposal.title or "",
            scope=proposal.scope or "",
            deliverables=deliverables,
            currency=currency,
            total_amount=total,
            milestones=milestone_terms,
        )
    ):
        issues.append(IssueOut(**rule_issue.as_dict()))

    # ---- the model's questions: only those about something the proposal does not already hold
    answered = {
        "total": total is not None, "currency": currency is not None, "revisions": revision_allowance is not None,
        "deliverables": bool(deliverables), "timeline": timeline is not None, "payment_terms": payment_terms is not None,
        "title": title is not None, "scope": scope is not None,
    }
    asked: set[str] = set()
    for question in raw.clarifications:
        question = question.strip()
        if not question or question.lower() in asked:
            continue
        # A question is about the first topic it names ("the total amount, per page?" is about the total).
        hits = [(m.start(), t) for t, pattern in _QUESTION_TOPICS.items() if (m := re.search(pattern, question, re.I))]
        if hits and answered[min(hits)[1]]:
            continue  # the proposal already holds the answer
        asked.add(question.lower())
        if len(asked) <= 5:
            flag("NEEDS_CLARIFICATION", question, source="model")

    return proposal, issues


def extract_terms(conn: sqlite3.Connection, project_id: str, provider_factory) -> ExtractionOut:
    messages = list_messages(conn, project_id)
    people = _people_messages(messages)
    if not people:
        raise InvalidInputError("There are no freelancer or client messages to read yet.", code="NO_CONVERSATION")

    try:
        provider: LLMProvider = provider_factory()
    except ProviderNotConfigured as exc:
        raise ServiceUnavailableError(str(exc), code="AI_NOT_CONFIGURED") from exc

    try:
        raw_text = provider.generate_json(SYSTEM_PROMPT, build_user_prompt(_transcript(messages)), output_json_schema())
    except ProviderUnavailable as exc:
        logger.warning("AI provider unavailable: %s", exc)
        raise ServiceUnavailableError(str(exc), code="AI_UNAVAILABLE") from exc

    raw = parse_model_output(raw_text)
    facts = analyse([(m.id, m.content) for m in people])
    proposal, issues = review_proposal(raw, facts, [m.content for m in people])

    proposal_id = new_id()
    with transaction(conn):
        conn.execute(
            "INSERT INTO ai_proposals (id, project_id, proposal_json, issues_json, provider, model, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                proposal_id,
                project_id,
                proposal.model_dump_json(),
                json.dumps([i.model_dump() for i in issues]),
                provider.name,
                provider.model,
                now_iso(),
            ),
        )

    note = (
        f"I proposed draft agreement terms from {len(people)} message(s). They are not saved or approved; "
        f"a person must review and edit them first. {len(issues)} point(s) need attention."
    )
    add_message(conn, project_id, "assistant", note)

    return ExtractionOut(
        proposal_id=proposal_id,
        proposal=proposal,
        issues=issues,
        limitations=LIMITATIONS,
        provider=provider.name,
        model=provider.model,
        messages_considered=len(people),
    )
