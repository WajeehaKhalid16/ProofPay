"""AI-assisted extraction of candidate memories.

The model proposes; the server checks. A candidate is kept only if:
- every cited message exists in this project and was written by a person
  (assistant notes are never evidence for what a person said);
- the evidence quote appears word for word in a cited message;
- any number in the statement also appears in the quote;
- approval/payment language in the statement is backed by the quote (so
  "might increase the budget to 650" cannot become "approved budget 650").
Kept candidates are stored with status 'candidate' and must be accepted by a
participant before they are used as memory. Nothing here creates agreement
terms, versions or approvals.
"""

import json
import re
import sqlite3
from decimal import Decimal

from pydantic import ValidationError

from app.agents.prompts.memory import SYSTEM_PROMPT, build_user_prompt
from app.agents.providers import ProviderNotConfigured, ProviderUnavailable
from app.api.schemas.memory import MemoryExtractionOut, RejectedCandidate
from app.conversations.messages import list_messages
from app.db import transaction
from app.db.helpers import new_id, now_iso
from app.errors import InvalidInputError, ServiceUnavailableError, UpstreamError
from app.identity.service import Actor
from app.memory import store
from app.memory.schema import RawMemoryBatch, output_json_schema
from app.retrieval.text import normalized_key, quote_in

MAX_MESSAGES = 200  # newest human messages sent to the model

_NUM_RE = re.compile(r"[0-9][0-9,]*(?:\.[0-9]+)?")
_AUTHORITY_RE = re.compile(r"\b(approv\w*|sign(?:ed)?[- ]off|signed|authori[sz]\w*|paid|invoiced|accepted)\b", re.I)

LIMITATIONS = [
    "Candidates are proposals. Nothing becomes memory until a participant accepts it.",
    "Each kept candidate quotes a human message word for word; the statement itself is still written by the AI.",
    "Memories describe what was said. They are not agreement terms, approvals or payment authority.",
]


def _numbers(text: str) -> set[Decimal]:
    out = set()
    for raw in _NUM_RE.findall(text):
        try:
            out.add(Decimal(raw.replace(",", "")))
        except ArithmeticError:
            continue
    return out


def parse(raw_text: str) -> RawMemoryBatch:
    try:
        data = json.loads(raw_text, parse_float=Decimal)
    except (json.JSONDecodeError, TypeError) as exc:
        raise UpstreamError("The AI returned text that is not valid JSON.", code="AI_INVALID_OUTPUT") from exc
    try:
        return RawMemoryBatch.model_validate(data)
    except ValidationError as exc:
        raise UpstreamError(
            f"The AI memory output did not match the required schema ({exc.error_count()} problem(s)); nothing was saved.",
            code="AI_INVALID_OUTPUT",
        ) from exc


def extract(conn: sqlite3.Connection, project_id: str, actor: Actor, provider_factory) -> MemoryExtractionOut:
    messages = list_messages(conn, project_id)
    human = [m for m in messages if m.role in ("freelancer", "client")][-MAX_MESSAGES:]
    if not human:
        raise InvalidInputError("There are no freelancer or client messages to remember yet.", code="NO_CONVERSATION")
    by_id = {m.id: m for m in human}
    active = store.list_memories(conn, project_id, statuses=["active"])
    active_ids = {m.id for m in active}

    try:
        provider = provider_factory()
    except ProviderNotConfigured as exc:
        raise ServiceUnavailableError(str(exc), code="AI_NOT_CONFIGURED") from exc
    transcript = "\n".join(f"[{m.id}] {m.role}: {m.content}" for m in human)
    existing = "\n".join(f"{m.id}: {m.statement}" for m in active)
    try:
        raw_text = provider.generate_json(SYSTEM_PROMPT, build_user_prompt(transcript, existing), output_json_schema())
    except ProviderUnavailable as exc:
        raise ServiceUnavailableError(str(exc), code="AI_UNAVAILABLE") from exc
    batch = parse(raw_text)

    rejected: list[RejectedCandidate] = []
    accepted_rows: list[tuple[dict, list[tuple[int, str, str]]]] = []
    batch_keys: dict[str, str] = {}
    extraction_id = new_id()

    for raw in batch.memories:
        statement = raw.statement.strip()
        if not statement or not raw.evidence_quote.strip():
            rejected.append(RejectedCandidate(statement=statement or "(empty)", reason="Empty statement or quote."))
            continue
        foreign = [i for i in raw.source_message_ids if i not in by_id]
        if foreign:
            reason = "cites messages that are not human messages in this project: " + ", ".join(f"#{i}" for i in foreign)
            rejected.append(RejectedCandidate(statement=statement, reason=reason.capitalize() + "."))
            continue
        quoting = [by_id[i] for i in raw.source_message_ids if quote_in(raw.evidence_quote, by_id[i].content)]
        if not quoting:
            rejected.append(RejectedCandidate(statement=statement, reason="The evidence quote does not appear in the cited messages."))
            continue
        if not _numbers(statement) <= _numbers(raw.evidence_quote):
            rejected.append(RejectedCandidate(statement=statement, reason="The statement contains numbers that are not in the quoted text."))
            continue
        if _AUTHORITY_RE.search(statement) and not _AUTHORITY_RE.search(raw.evidence_quote):
            rejected.append(
                RejectedCandidate(
                    statement=statement,
                    reason="The statement claims an approval, signature or payment that the quoted text does not contain.",
                )
            )
            continue
        supersedes = raw.supersedes_memory_id if raw.supersedes_memory_id in active_ids else None
        key = normalized_key(statement)
        sources = [(m.id, raw.evidence_quote.strip()[:500], m.role) for m in quoting]
        accepted_rows.append(
            (
                {"category": raw.category, "statement": statement, "basis": raw.basis, "key": key, "supersedes": supersedes},
                sources,
            )
        )

    ids: list[str] = []
    with transaction(conn):
        ts = now_iso()
        for row, sources in accepted_rows:
            mid = new_id()
            dup = conn.execute(
                "SELECT id FROM memories WHERE project_id = ? AND normalized_key = ? AND status IN ('active', 'candidate')",
                (project_id, row["key"]),
            ).fetchone()
            dup_id = dup["id"] if dup else batch_keys.get(row["key"])
            status = "duplicate" if dup_id else "candidate"
            conn.execute(
                "INSERT INTO memories (id, project_id, extraction_id, category, statement, basis, status, normalized_key,"
                " supersedes_id, duplicate_of_id, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    mid, project_id, extraction_id, row["category"], row["statement"], row["basis"], status, row["key"],
                    row["supersedes"], dup_id, ts, ts,
                ),
            )
            for message_id, excerpt, role in sources:
                conn.execute(
                    "INSERT INTO memory_sources (memory_id, message_id, excerpt, stated_by_role) VALUES (?, ?, ?, ?)",
                    (mid, message_id, excerpt, role),
                )
            store.record_event(conn, mid, "extracted", actor.participant_id)
            if dup_id:
                store.record_event(conn, mid, "duplicate", None, f"Same as {dup_id}")
            else:
                batch_keys[row["key"]] = mid
            ids.append(mid)

    by_id = {m.id: m for m in store.list_memories(conn, project_id) if m.id in set(ids)}
    candidates = [by_id[i] for i in ids]  # same order as the model proposed them
    return MemoryExtractionOut(
        extraction_id=extraction_id,
        candidates=candidates,
        rejected=rejected,
        messages_considered=len(human),
        provider=provider.name,
        model=provider.model,
        limitations=LIMITATIONS,
    )
