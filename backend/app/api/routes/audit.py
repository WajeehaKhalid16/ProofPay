"""Verification and audit (Phase 7). Read-only views built from database records."""

import sqlite3
from typing import Literal

from fastapi import APIRouter, Depends, Query, Response

from app.api.deps import get_db, project_actor
from app.api.schemas.audit import DecisionAudit, Timeline
from app.audit import service as audit
from app.db.helpers import now_iso
from app.identity.service import Actor

router = APIRouter(prefix="/projects/{project_id}/audit", tags=["verification and audit"])


@router.get("/timeline", response_model=Timeline)
def timeline(
    project_id: str,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=200),
    actor: Actor = Depends(project_actor),
    conn: sqlite3.Connection = Depends(get_db),
) -> Timeline:
    """Recorded events, oldest first, plus a hash-chain verification computed now."""
    return audit.timeline(conn, project_id, offset, limit)


@router.get("/decisions/{decision_id}", response_model=DecisionAudit)
def decision_audit(
    project_id: str, decision_id: str, actor: Actor = Depends(project_actor), conn: sqlite3.Connection = Depends(get_db)
) -> DecisionAudit:
    """One gateway decision with the exact approved version, conditions, reservation and invoice history."""
    return audit.decision_audit(conn, project_id, decision_id, actor)


@router.get("/export")
def export(
    project_id: str,
    format: Literal["json", "csv"] = "json",
    table: Literal["decisions", "invoices", "versions", "timeline"] = "decisions",
    actor: Actor = Depends(project_actor),
    conn: sqlite3.Connection = Depends(get_db),
) -> Response:
    """Download the project's audit records (JSON with a SHA-256 manifest, or one CSV table)."""
    stamp = now_iso().replace(":", "").replace("-", "")[:15]
    if format == "json":
        body, digest = audit.export_json(conn, project_id, actor)
        name = f"proofpay-audit-{project_id[:8]}-{stamp}.json"
        headers = {"Content-Disposition": f'attachment; filename="{name}"', "X-Content-SHA256": digest}
        return Response(body, media_type="application/json", headers=headers)
    body = audit.export_csv(conn, project_id, actor, table)
    name = f"proofpay-{table}-{project_id[:8]}-{stamp}.csv"
    return Response(body, media_type="text/csv; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="{name}"'})
