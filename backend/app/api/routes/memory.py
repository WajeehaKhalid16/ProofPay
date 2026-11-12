"""Long-term memory and the evidence-grounded assistant (Phase 4).

Memory is conversation context only. These routes cannot create, change or
approve agreement versions, and nothing that decides about agreements reads them.
"""

import sqlite3

from fastapi import APIRouter, Depends, Query

from app.agents import assistant
from app.api.deps import get_db, get_provider_factory, project_actor
from app.api.schemas.assistant import AskRequest, AssistantAnswer, AssistantTurns, EvidenceDetails
from app.api.schemas.memory import (
    Category,
    MemoryExtractionOut,
    MemoryHistory,
    MemoryList,
    MemoryOut,
    MemoryReview,
    MemorySearch,
    MemoryStatus,
)
from app.identity.service import Actor
from app.memory import extraction, store

router = APIRouter(prefix="/projects/{project_id}", tags=["memory and assistant"])


@router.get("/memories", response_model=MemoryList)
def list_memories(
    project_id: str,
    status: list[MemoryStatus] | None = Query(default=None),
    category: Category | None = None,
    actor: Actor = Depends(project_actor),
    conn: sqlite3.Connection = Depends(get_db),
) -> MemoryList:
    return MemoryList(memories=store.list_memories(conn, project_id, statuses=status, category=category))


@router.get("/memories/search", response_model=MemorySearch)
def search_memories(
    project_id: str,
    q: str = Query(min_length=1, max_length=500),
    limit: int = Query(default=8, ge=1, le=50),
    actor: Actor = Depends(project_actor),
    conn: sqlite3.Connection = Depends(get_db),
) -> MemorySearch:
    """Active memories ranked by keyword relevance to `q`."""
    return MemorySearch(query=q, results=store.search(conn, project_id, q, limit))


@router.post("/memories/extract", response_model=MemoryExtractionOut)
def extract_memories(
    project_id: str,
    actor: Actor = Depends(project_actor),
    conn: sqlite3.Connection = Depends(get_db),
    provider_factory=Depends(get_provider_factory),
) -> MemoryExtractionOut:
    """Ask the AI for candidate memories. Candidates are checked and stored, but not active until accepted."""
    return extraction.extract(conn, project_id, actor, provider_factory)


@router.post("/memories/review", response_model=MemoryList)
def review_memories(
    project_id: str, body: MemoryReview, actor: Actor = Depends(project_actor), conn: sqlite3.Connection = Depends(get_db)
) -> MemoryList:
    """Accept or reject candidate memories (persisting the accepted ones as active memory)."""
    return MemoryList(memories=store.review(conn, project_id, actor, body.accept, body.reject))


@router.get("/memories/{memory_id}", response_model=MemoryOut)
def get_memory(
    project_id: str, memory_id: str, actor: Actor = Depends(project_actor), conn: sqlite3.Connection = Depends(get_db)
) -> MemoryOut:
    return store.get_memory(conn, project_id, memory_id)


@router.get("/memories/{memory_id}/history", response_model=MemoryHistory)
def memory_history(
    project_id: str, memory_id: str, actor: Actor = Depends(project_actor), conn: sqlite3.Connection = Depends(get_db)
) -> MemoryHistory:
    return store.history(conn, project_id, memory_id)


@router.post("/assistant/ask", response_model=AssistantAnswer)
def ask(
    project_id: str,
    body: AskRequest,
    actor: Actor = Depends(project_actor),
    conn: sqlite3.Connection = Depends(get_db),
    provider_factory=Depends(get_provider_factory),
) -> AssistantAnswer:
    """Answer a project question with verified evidence, or abstain."""
    return assistant.ask(conn, project_id, actor, body.question, provider_factory)


@router.get("/assistant/turns", response_model=AssistantTurns)
def list_turns(
    project_id: str,
    limit: int = Query(default=50, ge=1, le=200),
    actor: Actor = Depends(project_actor),
    conn: sqlite3.Connection = Depends(get_db),
) -> AssistantTurns:
    return AssistantTurns(turns=assistant.list_turns(conn, project_id, limit))


@router.get("/assistant/turns/{turn_id}/evidence", response_model=EvidenceDetails)
def turn_evidence(
    project_id: str, turn_id: str, actor: Actor = Depends(project_actor), conn: sqlite3.Connection = Depends(get_db)
) -> EvidenceDetails:
    """Evidence of a stored answer, re-read from the database (project-scoped)."""
    return EvidenceDetails(turn_id=turn_id, evidence=assistant.evidence_details(conn, project_id, turn_id, actor))
