"""Evidence-grounded project assistant (Phase 4).

Trust hierarchy used for answers (a data-trust model, not an authorization check):
1. Approval records and fully approved frozen versions
2. Other structured records (frozen versions awaiting approval, the draft)
3. Human conversation
4. AI-extracted memories
5. AI proposals and model output

Two answer paths:
- Agreement questions (approved / agreed / total / price / terms / version /
  milestones / payment ...) are answered by CODE from the database. The model
  is not used, so it cannot invent a total. If no version is approved by both
  parties, the answer is an explicit abstention.
- Other questions are answered by the model from a bounded set of retrieved
  evidence. The server then keeps only evidence references that it gave the
  model (so they exist and belong to the project), forces an abstention when
  no valid evidence remains, and blocks answers that claim an approval no
  record supports.

Neither path can create, change or approve anything. These safeguards reduce
hallucination risk; they do not eliminate it.
"""

import json
import re
import sqlite3
from decimal import Decimal, InvalidOperation
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.agents.prompts.assistant import SYSTEM_PROMPT, build_user_prompt
from app.agents.providers import ProviderNotConfigured, ProviderUnavailable
from app.agreements import drafts
from app.agreements.extraction.checks import analyse
from app.agreements.versions import service as versions
from app.api.schemas.assistant import (
    AgreementRecords,
    ApprovalFact,
    AssistantAnswer,
    Contradiction,
    DraftFacts,
    EvidenceDetail,
    EvidenceRef,
    MilestoneFact,
    RejectedRef,
    VersionFacts,
)
from app.conversations.messages import list_messages
from app.db import transaction
from app.db.helpers import new_id, now_iso
from app.errors import NotFoundError
from app.identity.service import Actor
from app.memory import store as memory_store
from app.retrieval.keyword import rank

MAX_MESSAGES = 8
MAX_MEMORIES = 6
MAX_EXCERPT = 400

_AGREEMENT_RE = re.compile(
    r"\b(approv\w*|agree\w*|total|price\w*|cost\w*|budget\w*|amount\w*|terms?|contract\w*|version\w*|"
    r"milestone\w*|currenc\w*|pay\w*|invoice\w*|signed|sign[- ]off|final\w*)\b",
    re.I,
)
_APPROVAL_CLAIM_RE = re.compile(r"\b(is|was|were|are|been|has|have|got|fully)\s+(fully\s+)?(approved|signed|agreed)\b", re.I)
_CONVERSATION_APPROVAL_RE = re.compile(r"\b(approv\w*|agreed|sign(?:ed)?[- ]?off|deal)\b", re.I)
_NUM_RE = re.compile(r"(?<![\w.])[0-9][0-9,]*(?:\.[0-9]+)?")


class _ModelRef(BaseModel):
    model_config = ConfigDict(extra="forbid")
    type: str = Field(max_length=20)
    id: str = Field(max_length=80)


class _ModelContradiction(BaseModel):
    model_config = ConfigDict(extra="forbid")
    description: str = Field(max_length=500)
    evidence: list[_ModelRef] = Field(default=[], max_length=10)


class ModelAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["answered", "abstained"]
    answer: str = Field(min_length=1, max_length=3000)
    evidence: list[_ModelRef] = Field(default=[], max_length=20)
    contradictions: list[_ModelContradiction] = Field(default=[], max_length=10)


def is_agreement_question(question: str) -> bool:
    return bool(_AGREEMENT_RE.search(question))


# ---------------------------------------------------------------- structured records


def _version_facts(detail) -> VersionFacts:
    terms = detail.snapshot["terms"]
    return VersionFacts(
        version_no=detail.version_no,
        status=detail.status,
        content_hash=detail.content_hash,
        title=terms["title"],
        total_amount=terms["total_amount"],
        currency=terms["currency"],
        milestones=[MilestoneFact(name=m["name"], amount=m["amount"]) for m in terms["milestones"]],
        approvals=[ApprovalFact(role=a.role, participant_name=a.participant_name, approved_at=a.created_at) for a in detail.approvals],
    )


def agreement_records(conn: sqlite3.Connection, project_id: str, actor: Actor) -> tuple[AgreementRecords, list, object]:
    status = versions.agreement_status(conn, project_id)
    approved = versions.latest_approved(conn, project_id, actor)
    latest = (
        versions.get_version(conn, project_id, status.latest_version_no, actor) if status.latest_version_no else None
    )
    try:
        draft = drafts.get_draft(conn, project_id)
    except NotFoundError:
        draft = None
    records = AgreementRecords(
        state=status.state,
        approved_version=_version_facts(approved) if approved else None,
        latest_version=_version_facts(latest) if latest else None,
        draft=DraftFacts(
            revision=draft.revision,
            total_amount=draft.total_amount,
            currency=draft.currency,
            note="Editable draft. Not frozen and not approved.",
        )
        if draft
        else None,
        explanation=status.explanation,
    )
    return records, [approved, latest], draft


def _version_ref(detail, authoritative: bool) -> EvidenceRef:
    terms = detail.snapshot["terms"]
    return EvidenceRef(
        type="version",
        id=str(detail.version_no),
        label=f"Version {detail.version_no} ({detail.status.replace('_', ' ')})",
        excerpt=f"Total {terms['total_amount']} {terms['currency']}; hash {detail.content_hash[:12]}…",
        authoritative=authoritative,
    )


def _approval_refs(detail) -> list[EvidenceRef]:
    return [
        EvidenceRef(
            type="approval",
            id=a.id,
            label=f"Approval by {a.participant_name} ({a.role}) of version {detail.version_no}",
            excerpt=f"Approved {a.created_at}, hash {a.content_hash[:12]}…",
            authoritative=True,
        )
        for a in detail.approvals
    ]


def _draft_ref(draft) -> EvidenceRef:
    return EvidenceRef(
        type="draft",
        id="current",
        label=f"Editable draft, revision {draft.revision} (not approved)",
        excerpt=f"Total {draft.total_amount or 'not set'} {draft.currency or ''}".strip(),
        authoritative=False,
    )


def _message_ref(m) -> EvidenceRef:
    who = m.author_name or m.role
    return EvidenceRef(
        type="message",
        id=str(m.id),
        label=f"Message #{m.id} by {who} ({m.role})",
        excerpt=m.content[:MAX_EXCERPT],
        authoritative=False,
    )


def _memory_ref(mem) -> EvidenceRef:
    srcs = ", ".join(f"#{s.message_id}" for s in mem.sources)
    return EvidenceRef(
        type="memory",
        id=mem.id,
        label=f"Memory ({mem.category.replace('_', ' ')}, {mem.basis}; from {srcs})",
        excerpt=mem.statement[:MAX_EXCERPT],
        authoritative=False,
    )


# ---------------------------------------------------------------- contradictions


def _contradictions(records: AgreementRecords, messages, approved_detail, draft) -> tuple[list[Contradiction], list[str]]:
    contradictions: list[Contradiction] = []
    warnings: list[str] = []
    human = [m for m in messages if m.role != "assistant"]
    if records.approved_version:
        av = records.approved_version
        approved_total = Decimal(av.total_amount)
        facts = analyse([(m.id, m.content) for m in human])
        by_id = {m.id: m for m in human}
        conflicting = [
            m for m in facts.money
            if (m.total_like or m.currencies) and not m.per_unit and m.value != approved_total
            and m.value not in {Decimal(x.amount) for x in av.milestones}
        ]
        for mention in conflicting[-3:]:
            contradictions.append(
                Contradiction(
                    message=(
                        f"Message #{mention.message_id} mentions {mention.value}, but the approved version {av.version_no} "
                        f"total is {av.total_amount} {av.currency}. The approved version is authoritative until a new "
                        "version is approved by both parties."
                    ),
                    evidence=[_message_ref(by_id[mention.message_id]), _version_ref(approved_detail, True)],
                )
            )
        if draft and draft.total_amount and draft.total_amount != av.total_amount:
            contradictions.append(
                Contradiction(
                    message=(
                        f"The editable draft total is {draft.total_amount}, which differs from the approved total "
                        f"{av.total_amount}. Draft changes are not agreed until frozen and approved by both parties."
                    ),
                    evidence=[_draft_ref(draft), _version_ref(approved_detail, True)],
                )
            )
    else:
        claims = [m for m in human if _CONVERSATION_APPROVAL_RE.search(m.content)]
        if claims:
            warnings.append(
                "The conversation mentions approval or agreement (messages "
                + ", ".join(f"#{m.id}" for m in claims[-5:])
                + "), but no version has approval records from both parties. Conversation is not approval."
            )
    return contradictions, warnings


# ---------------------------------------------------------------- answering


def _agreement_answer(records: AgreementRecords, approved_detail, latest_detail, draft):
    evidence: list[EvidenceRef] = []
    if records.approved_version:
        av = records.approved_version
        names = {a.role: f"{a.participant_name} ({a.approved_at})" for a in av.approvals}
        parts = [
            f"The authoritative agreement is version {av.version_no}, approved by the freelancer {names['freelancer']} "
            f"and the client {names['client']}.",
            f"Approved total: {av.total_amount} {av.currency}.",
            "Milestones: " + "; ".join(f"{m.name} {m.amount} {av.currency}" for m in av.milestones) + ".",
        ]
        evidence += [_version_ref(approved_detail, True), *_approval_refs(approved_detail)]
        if records.latest_version and records.latest_version.version_no != av.version_no:
            lv = records.latest_version
            parts.append(
                f"Version {lv.version_no} (total {lv.total_amount} {lv.currency}) is frozen but {lv.status.replace('_', ' ')}; "
                "it is not agreed yet."
            )
            evidence.append(_version_ref(latest_detail, False))
        return "answered", " ".join(parts), "supported", None, evidence

    parts = ["No fully approved agreement exists for this project, so there are no approved terms to report."]
    if records.latest_version:
        lv = records.latest_version
        parts.append(
            f"Version {lv.version_no} (total {lv.total_amount} {lv.currency}) is frozen and "
            f"{lv.status.replace('_', ' ')}; it has approvals from: "
            + (", ".join(a.role for a in lv.approvals) or "nobody")
            + "."
        )
        evidence += [_version_ref(latest_detail, False), *_approval_refs(latest_detail)]
    if draft:
        parts.append(
            f"The editable draft (revision {draft.revision}) shows a total of {draft.total_amount or 'not set'}"
            f"{' ' + draft.currency if draft.currency else ''}, but a draft is not an agreement."
        )
        evidence.append(_draft_ref(draft))
    return "abstained", " ".join(parts), "not_applicable", "No version has been approved by both parties.", evidence


def _numbers(text: str) -> set[Decimal]:
    out = set()
    for raw in _NUM_RE.findall(text):
        try:
            out.add(Decimal(raw.replace(",", "")))
        except InvalidOperation:
            continue
    return out


def _general_answer(question, provider_factory, candidates: dict[tuple[str, str], EvidenceRef], records):
    """Returns (status, answer, confidence, abstention_reason, evidence, model_contradictions, warnings, rejected, generated_by)."""
    if not any(ref.type in ("message", "memory") for ref in candidates.values()):
        return ("abstained", "I could not find any conversation messages or memories about this question, so I cannot answer it.",
                "not_applicable", "No relevant conversation or memory found.", [], [], [], [], "none")
    try:
        provider = provider_factory()
    except ProviderNotConfigured as exc:
        return ("abstained", "AI answers are not configured. The related evidence found by keyword search is listed below.",
                "not_applicable", str(exc), [r for r in candidates.values() if r.type in ("message", "memory")], [], [], [], "none")

    block = "\n".join(f"[{t}:{i}] {ref.label}: {ref.excerpt}" for (t, i), ref in candidates.items())
    schema = ModelAnswer.model_json_schema()
    try:
        raw = provider.generate_json(SYSTEM_PROMPT, build_user_prompt(question, block), schema)
    except ProviderUnavailable as exc:
        return ("abstained", "The AI model could not be reached, so no answer was generated.", "not_applicable", str(exc),
                [], [], [], [], "none")
    try:
        parsed = ModelAnswer.model_validate(json.loads(raw))
    except (json.JSONDecodeError, TypeError, ValidationError):
        return ("abstained", "The AI returned an answer in an invalid format, so it was discarded.", "not_applicable",
                "Invalid model output.", [], [], [], [], "model")

    rejected: list[RejectedRef] = []

    def verify(refs: list[_ModelRef]) -> list[EvidenceRef]:
        good: list[EvidenceRef] = []
        for r in refs:
            ref = candidates.get((r.type, r.id))
            if ref is None:
                rejected.append(RejectedRef(type=r.type, id=r.id, reason="Not one of the evidence items provided for this project."))
            elif ref not in good:
                good.append(ref)
        return good

    evidence = verify(parsed.evidence)
    contradictions = [Contradiction(message=c.description, evidence=verify(c.evidence)) for c in parsed.contradictions]
    warnings: list[str] = []
    if rejected:
        warnings.append(f"{len(rejected)} reference(s) from the AI did not match real project evidence and were removed.")

    if parsed.status == "abstained":
        return ("abstained", parsed.answer, "not_applicable", "The AI found the evidence insufficient.", evidence,
                contradictions, warnings, rejected, "model")
    if not evidence:
        return ("abstained", "The AI's answer was not backed by any valid evidence reference, so it is not shown.",
                "not_applicable", "No valid evidence cited.", [], contradictions, warnings, rejected, "model")
    if records.approved_version is None and _APPROVAL_CLAIM_RE.search(parsed.answer):
        return ("abstained",
                "The AI's answer claimed something was approved, but no version has approval records from both parties, "
                "so the answer was withheld.",
                "not_applicable", "Unsupported approval claim.", evidence, contradictions, warnings, rejected, "model")

    confidence = "supported"
    cited_numbers: set[Decimal] = set()
    for ref in evidence:
        cited_numbers |= _numbers(ref.excerpt + " " + ref.label)
    unsupported = sorted(_numbers(parsed.answer) - cited_numbers)
    if unsupported:
        confidence = "partially_supported"
        warnings.append(
            "The answer contains numbers not found in its cited evidence: " + ", ".join(str(n) for n in unsupported) + "."
        )
    if any(ref.type == "memory" for ref in evidence) and not any(ref.type == "message" for ref in evidence):
        warnings.append("This answer relies on AI-extracted memories. Check the source messages linked to each memory.")
    return ("answered", parsed.answer, confidence, None, evidence, contradictions, warnings, rejected, "model")


def ask(conn: sqlite3.Connection, project_id: str, actor: Actor, question: str, provider_factory) -> AssistantAnswer:
    records, (approved_detail, latest_detail), draft = agreement_records(conn, project_id, actor)
    messages = list_messages(conn, project_id)
    contradictions, warnings = _contradictions(records, messages, approved_detail, draft)
    kind = "agreement" if is_agreement_question(question) else "general"

    human = [m for m in messages if m.role != "assistant"]
    related_messages = [m for m, _ in rank(question, human, lambda m: m.content, MAX_MESSAGES)]
    related_memories = [s.memory for s in memory_store.search(conn, project_id, question, MAX_MEMORIES)]

    rejected: list[RejectedRef] = []
    if kind == "agreement":
        status, answer, confidence, reason, evidence = _agreement_answer(records, approved_detail, latest_detail, draft)
        generated_by = "records"
        # Related conversation is shown as context, clearly not authoritative.
        evidence += [_message_ref(m) for m in related_messages[:4]]
    else:
        candidates: dict[tuple[str, str], EvidenceRef] = {}
        for m in related_messages:
            candidates[("message", str(m.id))] = _message_ref(m)
        for mem in related_memories:
            candidates[("memory", mem.id)] = _memory_ref(mem)
        if draft:
            candidates[("draft", "current")] = _draft_ref(draft)
        if approved_detail:
            candidates[("version", str(approved_detail.version_no))] = _version_ref(approved_detail, True)
            for ref in _approval_refs(approved_detail):
                candidates[("approval", ref.id)] = ref
        if latest_detail and (not approved_detail or latest_detail.version_no != approved_detail.version_no):
            candidates[("version", str(latest_detail.version_no))] = _version_ref(latest_detail, False)
        (status, answer, confidence, reason, evidence, model_contradictions, more_warnings, rejected,
         generated_by) = _general_answer(question, provider_factory, candidates, records)
        contradictions = contradictions + model_contradictions
        warnings = warnings + more_warnings

    result = AssistantAnswer(
        id=new_id(),
        question=question,
        asked_by_name=actor.display_name,
        kind=kind,
        status=status,
        answer=answer,
        confidence=confidence,
        generated_by=generated_by,
        abstention_reason=reason,
        agreement_records=records,
        evidence=evidence,
        contradictions=contradictions,
        warnings=warnings,
        rejected_references=rejected,
        created_at=now_iso(),
    )
    with transaction(conn):
        conn.execute(
            "INSERT INTO assistant_turns (id, project_id, asked_by, question, response_json, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (result.id, project_id, actor.participant_id, question, result.model_dump_json(), result.created_at),
        )
    return result


def list_turns(conn: sqlite3.Connection, project_id: str, limit: int = 50) -> list[AssistantAnswer]:
    rows = conn.execute(
        "SELECT response_json FROM assistant_turns WHERE project_id = ? ORDER BY created_at DESC, rowid DESC LIMIT ?",
        (project_id, limit),
    ).fetchall()
    return [AssistantAnswer.model_validate_json(r["response_json"]) for r in reversed(rows)]


def evidence_details(conn: sqlite3.Connection, project_id: str, turn_id: str, actor: Actor) -> list[EvidenceDetail]:
    """Re-read every evidence item of a stored answer from the database, scoped to the project."""
    row = conn.execute(
        "SELECT response_json FROM assistant_turns WHERE id = ? AND project_id = ?", (turn_id, project_id)
    ).fetchone()
    if row is None:
        raise NotFoundError("Answer not found.", code="TURN_NOT_FOUND")
    answer = AssistantAnswer.model_validate_json(row["response_json"])
    refs = {(e.type, e.id): e for e in answer.evidence}
    for c in answer.contradictions:
        refs.update({(e.type, e.id): e for e in c.evidence})
    out: list[EvidenceDetail] = []
    for (kind, ident), ref in refs.items():
        content: dict = {}
        exists = True
        try:
            if kind == "message":
                m = conn.execute(
                    "SELECT m.id, m.role, m.content, m.created_at, p.display_name AS author FROM messages m"
                    " LEFT JOIN participants p ON p.id = m.participant_id WHERE m.id = ? AND m.project_id = ?",
                    (int(ident), project_id),
                ).fetchone()
                exists = m is not None
                content = dict(m) if m else {}
            elif kind == "memory":
                content = memory_store.get_memory(conn, project_id, ident).model_dump()
            elif kind == "draft":
                content = drafts.get_draft(conn, project_id).model_dump(include={"revision", "status", "title", "total_amount", "currency", "milestones"})
            elif kind == "version":
                content = versions.get_version(conn, project_id, int(ident), actor).model_dump(exclude={"canonical_json"})
            elif kind == "approval":
                a = conn.execute(
                    "SELECT a.id, a.role, a.content_hash, a.created_at, v.version_no, p.display_name AS participant_name"
                    " FROM agreement_approvals a JOIN agreement_versions v ON v.id = a.version_id"
                    " JOIN participants p ON p.id = a.participant_id WHERE a.id = ? AND a.project_id = ?",
                    (ident, project_id),
                ).fetchone()
                exists = a is not None
                content = dict(a) if a else {}
        except (NotFoundError, ValueError):
            exists, content = False, {}
        out.append(EvidenceDetail(type=kind, id=ident, exists=exists, authoritative=ref.authoritative, content=content))
    return out
