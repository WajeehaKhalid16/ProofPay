"""Agreement versions and approvals (Phase 3).

All routes require a session for this project. Roles, ids, statuses and hashes
are never taken from the client: the approving role comes from the session, and
the submitted content_hash is only compared with the stored one.
"""

import sqlite3

from fastapi import APIRouter, Depends, Path, status

from app.agreements.versions import service
from app.api.deps import expected_revision, get_db, project_actor
from app.api.schemas.drafts import DraftOut
from app.api.schemas.versions import (
    AgreementStatus,
    ApprovalList,
    ApproveRequest,
    ChainVerification,
    FreezeRequest,
    VersionDetail,
    VersionList,
)
from app.errors import NotFoundError
from app.identity.service import Actor

router = APIRouter(prefix="/projects/{project_id}", tags=["agreement versions"])

VersionNo = Path(ge=1, le=100000)


@router.post("/versions", response_model=VersionDetail, status_code=status.HTTP_201_CREATED)
def freeze(
    project_id: str,
    body: FreezeRequest,
    actor: Actor = Depends(project_actor),
    revision: int = Depends(expected_revision),
    conn: sqlite3.Connection = Depends(get_db),
) -> VersionDetail:
    """Freeze the draft (at the If-Match revision) into a new version. Requires {"confirm": true}."""
    return service.freeze(conn, project_id, actor, revision)


@router.get("/versions", response_model=VersionList)
def list_versions(project_id: str, actor: Actor = Depends(project_actor), conn: sqlite3.Connection = Depends(get_db)) -> VersionList:
    return VersionList(versions=service.list_versions(conn, project_id))


@router.get("/versions/verify", response_model=ChainVerification)
def verify_chain(project_id: str, actor: Actor = Depends(project_actor), conn: sqlite3.Connection = Depends(get_db)) -> ChainVerification:
    return service.verify_chain(conn, project_id)


@router.get("/versions/{version_no}", response_model=VersionDetail)
def get_version(
    project_id: str, version_no: int = VersionNo, actor: Actor = Depends(project_actor), conn: sqlite3.Connection = Depends(get_db)
) -> VersionDetail:
    return service.get_version(conn, project_id, version_no, actor)


@router.get("/versions/{version_no}/approvals", response_model=ApprovalList)
def list_approvals(
    project_id: str, version_no: int = VersionNo, actor: Actor = Depends(project_actor), conn: sqlite3.Connection = Depends(get_db)
) -> ApprovalList:
    return ApprovalList(approvals=service.list_approvals(conn, project_id, version_no))


@router.post("/versions/{version_no}/approvals", response_model=VersionDetail, status_code=status.HTTP_201_CREATED)
def approve(
    project_id: str,
    body: ApproveRequest,
    version_no: int = VersionNo,
    actor: Actor = Depends(project_actor),
    conn: sqlite3.Connection = Depends(get_db),
) -> VersionDetail:
    """Approve one exact version as the signed-in participant, in their own role."""
    return service.approve(conn, project_id, version_no, actor, body.content_hash)


@router.get("/agreement/status", response_model=AgreementStatus)
def agreement_status(project_id: str, actor: Actor = Depends(project_actor), conn: sqlite3.Connection = Depends(get_db)) -> AgreementStatus:
    return service.agreement_status(conn, project_id)


@router.get("/agreement/approved", response_model=VersionDetail)
def latest_approved(project_id: str, actor: Actor = Depends(project_actor), conn: sqlite3.Connection = Depends(get_db)) -> VersionDetail:
    """The authoritative agreement: the latest version approved by both parties (404 if none)."""
    version = service.latest_approved(conn, project_id, actor)
    if version is None:
        raise NotFoundError("No fully approved agreement exists for this project.", code="NO_APPROVED_AGREEMENT")
    return version


@router.post("/draft/from-version/{version_no}", response_model=DraftOut)
def draft_from_version(
    project_id: str,
    version_no: int = VersionNo,
    actor: Actor = Depends(project_actor),
    revision: int = Depends(expected_revision),
    conn: sqlite3.Connection = Depends(get_db),
) -> DraftOut:
    """Copy a frozen version's terms into the editable draft. The version itself never changes."""
    return service.draft_from_version(conn, project_id, version_no, revision)
