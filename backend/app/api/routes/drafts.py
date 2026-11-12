"""Agreement draft routes.

Every write except the initial create requires If-Match: "<revision>" (the
`revision` from the last draft response). Stale revisions get 409
REVISION_CONFLICT and nothing is changed.
"""

import sqlite3

from fastapi import APIRouter, Body, Depends, status

from app.agreements import drafts as service
from app.api.deps import expected_revision, get_db, project_actor
from app.identity.service import Actor
from app.api.schemas.drafts import ApplyMilestoneSum, DraftIn, DraftOut, MilestoneCreate, MilestoneOrder, MilestoneUpdate

router = APIRouter(prefix="/projects/{project_id}/draft", tags=["agreement draft"])


@router.get("", response_model=DraftOut)
def get_draft(project_id: str, actor: Actor = Depends(project_actor), conn: sqlite3.Connection = Depends(get_db)) -> DraftOut:
    return service.get_draft(conn, project_id)


@router.post("", response_model=DraftOut, status_code=status.HTTP_201_CREATED)
def create_draft(
    project_id: str, body: DraftIn | None = Body(default=None), actor: Actor = Depends(project_actor), conn: sqlite3.Connection = Depends(get_db)
) -> DraftOut:
    return service.create_draft(conn, project_id, body)


@router.put("", response_model=DraftOut)
def replace_draft(
    project_id: str,
    body: DraftIn,
    revision: int = Depends(expected_revision),
    actor: Actor = Depends(project_actor), conn: sqlite3.Connection = Depends(get_db),
) -> DraftOut:
    return service.replace_draft(conn, project_id, body, revision)


@router.post("/apply-milestone-sum", response_model=DraftOut)
def apply_milestone_sum(
    project_id: str,
    body: ApplyMilestoneSum,
    revision: int = Depends(expected_revision),
    actor: Actor = Depends(project_actor), conn: sqlite3.Connection = Depends(get_db),
) -> DraftOut:
    """Set the total to the milestone sum. Requires {"confirm": true}."""
    return service.apply_milestone_sum(conn, project_id, revision)


@router.post("/review-ai-fields", response_model=DraftOut)
def review_ai_fields(
    project_id: str, revision: int = Depends(expected_revision), actor: Actor = Depends(project_actor), conn: sqlite3.Connection = Depends(get_db)
) -> DraftOut:
    """Mark AI-proposed values as reviewed by a person. This is not approval."""
    return service.review_ai_fields(conn, project_id, revision)


@router.post("/milestones", response_model=DraftOut, status_code=status.HTTP_201_CREATED)
def add_milestone(
    project_id: str,
    body: MilestoneCreate,
    revision: int = Depends(expected_revision),
    actor: Actor = Depends(project_actor), conn: sqlite3.Connection = Depends(get_db),
) -> DraftOut:
    return service.add_milestone(conn, project_id, body, revision)


@router.put("/milestones/order", response_model=DraftOut)
def reorder_milestones(
    project_id: str,
    body: MilestoneOrder,
    revision: int = Depends(expected_revision),
    actor: Actor = Depends(project_actor), conn: sqlite3.Connection = Depends(get_db),
) -> DraftOut:
    return service.reorder_milestones(conn, project_id, body.milestone_ids, revision)


@router.patch("/milestones/{milestone_id}", response_model=DraftOut)
def update_milestone(
    project_id: str,
    milestone_id: str,
    body: MilestoneUpdate,
    revision: int = Depends(expected_revision),
    actor: Actor = Depends(project_actor), conn: sqlite3.Connection = Depends(get_db),
) -> DraftOut:
    return service.update_milestone(conn, project_id, milestone_id, body, revision)


@router.delete("/milestones/{milestone_id}", response_model=DraftOut)
def delete_milestone(
    project_id: str,
    milestone_id: str,
    revision: int = Depends(expected_revision),
    actor: Actor = Depends(project_actor), conn: sqlite3.Connection = Depends(get_db),
) -> DraftOut:
    return service.delete_milestone(conn, project_id, milestone_id, revision)
