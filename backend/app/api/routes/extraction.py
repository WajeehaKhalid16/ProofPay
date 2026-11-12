import sqlite3

from fastapi import APIRouter, Depends

from app.agents.providers import describe_status
from app.agreements.extraction.service import extract_terms
from app.api.deps import get_db, get_provider_factory, get_settings_dep, project_actor
from app.identity.service import Actor
from app.api.schemas.extraction import AIStatus, ExtractionOut
from app.config import Settings

router = APIRouter(tags=["ai extraction"])


@router.get("/ai/status", response_model=AIStatus)
def ai_status(settings: Settings = Depends(get_settings_dep)) -> AIStatus:
    configured, provider, message = describe_status(settings)
    return AIStatus(configured=configured, provider=provider, message=message)


@router.post("/projects/{project_id}/extraction", response_model=ExtractionOut)
def propose_terms(
    project_id: str,
    actor: Actor = Depends(project_actor),
    conn: sqlite3.Connection = Depends(get_db),
    provider_factory=Depends(get_provider_factory),
) -> ExtractionOut:
    """Ask the AI to propose terms. The result is NOT saved to the draft."""
    return extract_terms(conn, project_id, provider_factory)
