"""Frozen agreement versions, bilateral approvals, status and hash-chain checks.

Trust rules enforced here:
- Only a complete, valid draft at the exact revision the caller saw can be frozen.
- Freezing is atomic (BEGIN IMMEDIATE): revision check, snapshot, version
  number and hash are computed and stored in one transaction, so concurrent
  freezes cannot create duplicate or out-of-order versions.
- A frozen version is never edited (also enforced by database triggers).
- An approval binds one participant, in their own role, to one version and
  its exact hash. Approvals never carry over to another version.
- Only the latest version can be approved. A version is fully approved when
  both the freelancer and the client have approved it. The authoritative
  agreement is the latest fully approved version.

This is a tamper-evident hash chain stored in SQLite. It is not a blockchain
and not immutable: someone with direct database access can change rows, but
verification will then report the chain as invalid.
"""

import hashlib
import json
import sqlite3
from dataclasses import dataclass

from app.agreements import drafts
from app.agreements.versions.canonical import (
    GENESIS_HASH,
    CanonicalError,
    build_snapshot,
    canonical_bytes,
    comparable_terms,
    content_hash,
    terms_from_draft,
)
from app.api.schemas.common import IssueOut
from app.api.schemas.drafts import DraftIn, DraftOut, MilestoneIn
from app.api.schemas.versions import (
    AgreementStatus,
    ApprovalOut,
    ChainProblem,
    ChainVerification,
    VersionDetail,
    VersionSummary,
)
from app.conversations.projects import touch_project
from app.db import read_snapshot, transaction
from app.db.helpers import new_id, now_iso
from app.errors import AppError, ConflictError, InvalidInputError, NotFoundError
from app.identity.service import ROLES, Actor

CHAIN_EXPLANATION = (
    "Tamper-evident hash chain: each version's SHA-256 hash covers its canonical terms and the previous "
    "version's hash. Verification recomputes every hash. This detects changes to stored versions; it is "
    "not a blockchain and does not make the database immutable."
)


class DraftIncompleteError(AppError):
    status_code = 422
    code = "DRAFT_INCOMPLETE"


# ---------------------------------------------------------------- reading helpers


@dataclass
class _Version:
    row: sqlite3.Row
    snapshot: dict
    approvals: list[sqlite3.Row]

    @property
    def number(self) -> int:
        return self.row["version_no"]

    @property
    def approved_roles(self) -> list[str]:
        return [r for r in ROLES if any(a["role"] == r for a in self.approvals)]

    @property
    def fully_approved(self) -> bool:
        return len(self.approved_roles) == 2


def _load_versions(conn: sqlite3.Connection, project_id: str) -> list[_Version]:
    rows = conn.execute(
        """SELECT v.*, p.display_name AS frozen_by_name FROM agreement_versions v
           JOIN participants p ON p.id = v.frozen_by
           WHERE v.project_id = ? ORDER BY v.version_no""",
        (project_id,),
    ).fetchall()
    approvals = conn.execute(
        """SELECT a.*, v.version_no, p.display_name AS participant_name FROM agreement_approvals a
           JOIN agreement_versions v ON v.id = a.version_id
           JOIN participants p ON p.id = a.participant_id
           WHERE a.project_id = ? ORDER BY a.created_at, a.rowid""",
        (project_id,),
    ).fetchall()
    out = []
    for r in rows:
        try:
            snapshot = json.loads(r["snapshot_json"])
        except json.JSONDecodeError:
            snapshot = {}
        out.append(_Version(r, snapshot, [a for a in approvals if a["version_id"] == r["id"]]))
    return out


def _status(v: _Version, versions: list[_Version]) -> str:
    later = [o for o in versions if o.number > v.number]
    if v.fully_approved:
        return "superseded" if any(o.fully_approved for o in later) else "fully_approved"
    if later:
        return "superseded"  # an unapproved older version can no longer be approved
    return "partially_approved" if v.approved_roles else "awaiting_approvals"


def _approval_out(a: sqlite3.Row) -> ApprovalOut:
    return ApprovalOut(
        id=a["id"],
        version_no=a["version_no"],
        participant_id=a["participant_id"],
        participant_name=a["participant_name"],
        role=a["role"],
        content_hash=a["content_hash"],
        created_at=a["created_at"],
    )


def _summary(v: _Version, versions: list[_Version]) -> VersionSummary:
    terms = v.snapshot.get("terms", {})
    return VersionSummary(
        version_no=v.number,
        content_hash=v.row["content_hash"],
        previous_hash=v.row["previous_hash"],
        status=_status(v, versions),
        approved_roles=v.approved_roles,
        is_latest=v.number == versions[-1].number,
        frozen_by_name=v.row["frozen_by_name"],
        frozen_from_draft_revision=v.row["draft_revision"],
        total_amount=terms.get("total_amount"),
        currency=terms.get("currency"),
        created_at=v.row["created_at"],
    )


def _approve_block_reason(v: _Version, versions: list[_Version], actor: Actor) -> str | None:
    if v.number != versions[-1].number:
        return "Only the latest version can be approved."
    if actor.role in v.approved_roles:
        return f"You have already approved version {v.number}."
    return None


def list_versions(conn: sqlite3.Connection, project_id: str) -> list[VersionSummary]:
    with read_snapshot(conn):
        versions = _load_versions(conn, project_id)
    return [_summary(v, versions) for v in versions]


def get_version(conn: sqlite3.Connection, project_id: str, version_no: int, actor: Actor) -> VersionDetail:
    with read_snapshot(conn):
        versions = _load_versions(conn, project_id)
    v = next((o for o in versions if o.number == version_no), None)
    if v is None:
        raise NotFoundError(f"Version {version_no} does not exist.", code="VERSION_NOT_FOUND")
    reason = _approve_block_reason(v, versions, actor)
    return VersionDetail(
        **_summary(v, versions).model_dump(),
        snapshot=v.snapshot,
        canonical_json=v.row["snapshot_json"],
        approvals=[_approval_out(a) for a in v.approvals],
        can_approve=reason is None,
        approve_blocked_reason=reason,
    )


def list_approvals(conn: sqlite3.Connection, project_id: str, version_no: int) -> list[ApprovalOut]:
    with read_snapshot(conn):
        versions = _load_versions(conn, project_id)
    v = next((o for o in versions if o.number == version_no), None)
    if v is None:
        raise NotFoundError(f"Version {version_no} does not exist.", code="VERSION_NOT_FOUND")
    return [_approval_out(a) for a in v.approvals]


def latest_approved(conn: sqlite3.Connection, project_id: str, actor: Actor) -> VersionDetail | None:
    """The authoritative agreement: the latest fully approved frozen version."""
    with read_snapshot(conn):
        versions = _load_versions(conn, project_id)
    approved = [v for v in versions if v.fully_approved]
    if not approved:
        return None
    return get_version(conn, project_id, approved[-1].number, actor)


def agreement_status(conn: sqlite3.Connection, project_id: str) -> AgreementStatus:
    with read_snapshot(conn):
        versions = _load_versions(conn, project_id)
        try:
            draft = drafts.get_draft(conn, project_id)
        except NotFoundError:
            draft = None
    approved = [v for v in versions if v.fully_approved]
    latest = versions[-1] if versions else None
    differs = None
    if draft is not None and latest is not None:
        differs = comparable_terms(terms_from_draft(draft)) != comparable_terms(latest.snapshot.get("terms", {}))
    if latest is None:
        state, text = "draft_only", "No frozen version exists yet. Nothing has been agreed."
    else:
        status = _status(latest, versions)
        state = status if status != "superseded" else "awaiting_approvals"
        text = {
            "awaiting_approvals": f"Version {latest.number} is frozen and waiting for both approvals.",
            "partially_approved": f"Version {latest.number} has one of two approvals.",
            "fully_approved": f"Version {latest.number} is approved by both the freelancer and the client.",
        }[state]
        if approved and approved[-1].number != latest.number:
            text += f" The authoritative agreement is still version {approved[-1].number}."
    if differs:
        text += " The editable draft has changed since the latest version; those changes are not agreed."
    return AgreementStatus(
        state=state,
        latest_version_no=latest.number if latest else None,
        latest_version_status=_status(latest, versions) if latest else None,
        latest_approved_version_no=approved[-1].number if approved else None,
        draft_revision=draft.revision if draft else None,
        draft_differs_from_latest_version=differs,
        explanation=text,
    )


# ---------------------------------------------------------------- freezing


def freeze(conn: sqlite3.Connection, project_id: str, actor: Actor, expected_revision: int) -> VersionDetail:
    """Freeze the draft at `expected_revision` into the next version, atomically."""
    with transaction(conn):
        row = drafts._claim(conn, project_id, expected_revision)  # 404 / 409 stale revision
        draft: DraftOut = drafts.get_draft(conn, project_id)  # same transaction: exactly this revision
        if not draft.validation.is_complete:
            raise DraftIncompleteError(
                "The draft cannot be frozen until every check passes.",
                fields=[{"field": i.field or "draft", "message": f"{i.code}: {i.message}"} for i in draft.validation.issues],
            )
        terms = terms_from_draft(draft)
        participants = {
            p["role"]: {"participant_id": p["id"], "display_name": p["display_name"], "billing_email": p["billing_email"]}
            for p in conn.execute(
                "SELECT id, role, display_name, billing_email FROM participants WHERE project_id = ?", (project_id,)
            )
        }
        last = conn.execute(
            "SELECT version_no, content_hash, snapshot_json FROM agreement_versions WHERE project_id = ?"
            " ORDER BY version_no DESC LIMIT 1",
            (project_id,),
        ).fetchone()
        if last is not None:
            last_snapshot = json.loads(last["snapshot_json"])
            same_terms = comparable_terms(last_snapshot["terms"]) == comparable_terms(terms)
            same_parties = last_snapshot.get("participants") == participants
            if same_terms and same_parties:
                raise InvalidInputError(
                    f"The draft has the same terms as version {last['version_no']}. Change the draft before freezing a new version.",
                    code="VERSION_UNCHANGED",
                )
        version_no = (last["version_no"] + 1) if last else 1
        previous = last["content_hash"] if last else GENESIS_HASH
        snapshot = build_snapshot(
            project_id=project_id,
            version_no=version_no,
            previous_hash=previous,
            draft_revision=row["revision"],
            participants=participants,
            terms=terms,
        )
        try:
            body = canonical_bytes(snapshot)
        except CanonicalError as exc:  # pragma: no cover - drafts only hold canonical values
            raise InvalidInputError(f"The draft could not be canonicalized: {exc}") from exc
        conn.execute(
            "INSERT INTO agreement_versions (id, project_id, version_no, snapshot_json, content_hash, previous_hash,"
            " draft_revision, frozen_by, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                new_id(), project_id, version_no, body.decode("utf-8"), hashlib.sha256(body).hexdigest(),
                previous, row["revision"], actor.participant_id, now_iso(),
            ),
        )
        touch_project(conn, project_id)
    return get_version(conn, project_id, version_no, actor)


# ---------------------------------------------------------------- approvals


def approve(conn: sqlite3.Connection, project_id: str, version_no: int, actor: Actor, seen_hash: str) -> VersionDetail:
    """Record the actor's approval of one exact version, in their own role."""
    with transaction(conn):
        versions = _load_versions(conn, project_id)
        v = next((o for o in versions if o.number == version_no), None)
        if v is None:
            raise NotFoundError(f"Version {version_no} does not exist.", code="VERSION_NOT_FOUND")
        if v.number != versions[-1].number:
            raise ConflictError(
                f"Version {version_no} has been replaced by version {versions[-1].number}. Review and approve the latest version.",
                code="VERSION_SUPERSEDED",
            )
        if seen_hash != v.row["content_hash"]:
            raise ConflictError(
                "The version you approved does not match the stored version (hash differs). Reload and review it again.",
                code="HASH_MISMATCH",
            )
        if actor.role in v.approved_roles:
            raise ConflictError(f"The {actor.role} has already approved version {version_no}.", code="ALREADY_APPROVED")
        conn.execute(
            "INSERT INTO agreement_approvals (id, version_id, project_id, participant_id, role, content_hash, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (new_id(), v.row["id"], project_id, actor.participant_id, actor.role, v.row["content_hash"], now_iso()),
        )
        touch_project(conn, project_id)
    return get_version(conn, project_id, version_no, actor)


# ---------------------------------------------------------------- new draft from a version


def draft_from_version(
    conn: sqlite3.Connection, project_id: str, version_no: int, expected_revision: int
) -> DraftOut:
    """Load a frozen version's terms into the editable draft. The version is untouched."""
    v = next((o for o in _load_versions(conn, project_id) if o.number == version_no), None)
    if v is None:
        raise NotFoundError(f"Version {version_no} does not exist.", code="VERSION_NOT_FOUND")
    terms = v.snapshot["terms"]
    existing = {m["id"] for m in conn.execute("SELECT id FROM agreement_milestones WHERE project_id = ?", (project_id,))}
    body = DraftIn(
        title=terms["title"],
        scope=terms["scope"],
        deliverables=terms["deliverables"],
        currency=terms["currency"],
        total_amount=terms["total_amount"],
        revision_allowance=terms["revision_allowance"],
        additional_terms=terms["additional_terms"],
        milestones=[
            MilestoneIn(
                id=m["milestone_id"] if m["milestone_id"] in existing else None,
                name=m["name"],
                description=m["description"],
                amount=m["amount"],
            )
            for m in terms["milestones"]
        ],
    )
    return drafts.replace_draft(conn, project_id, body, expected_revision)


# ---------------------------------------------------------------- chain verification


def verify_chain(conn: sqlite3.Connection, project_id: str) -> ChainVerification:
    rows = conn.execute(
        "SELECT version_no, snapshot_json, content_hash, previous_hash FROM agreement_versions"
        " WHERE project_id = ? ORDER BY version_no",
        (project_id,),
    ).fetchall()
    if not rows:
        return ChainVerification(status="empty", versions_checked=0, head_hash=None, problems=[], explanation=CHAIN_EXPLANATION)

    problems: list[ChainProblem] = []

    def problem(n, code, message):
        problems.append(ChainProblem(version_no=n, code=code, message=message))

    seen_hashes: set[str] = set()
    expected_prev = GENESIS_HASH
    for index, r in enumerate(rows, start=1):
        n = r["version_no"]
        if n != index:
            problem(n, "VERSION_MISSING", f"Expected version {index} but found version {n}; a version is missing.")
        try:
            snapshot = json.loads(r["snapshot_json"])
            recomputed_bytes = canonical_bytes(snapshot)
        except (json.JSONDecodeError, CanonicalError) as exc:
            problem(n, "SNAPSHOT_UNREADABLE", f"Stored snapshot is not a valid canonical snapshot ({exc}).")
            expected_prev = r["content_hash"]
            continue
        recomputed = hashlib.sha256(recomputed_bytes).hexdigest()
        if recomputed_bytes.decode("utf-8") != r["snapshot_json"]:
            problem(n, "SNAPSHOT_NOT_CANONICAL", "Stored snapshot text is not in canonical form.")
        if recomputed != r["content_hash"]:
            problem(n, "HASH_MISMATCH", "Recomputed hash differs from the stored hash: the snapshot was altered.")
        if snapshot.get("version_no") != n or snapshot.get("project_id") != project_id:
            problem(n, "SNAPSHOT_IDENTITY_MISMATCH", "Snapshot version number or project does not match its record.")
        if r["previous_hash"] != expected_prev or snapshot.get("previous_hash") != expected_prev:
            problem(n, "PREVIOUS_HASH_MISMATCH", "This version does not point to the previous version's hash.")
        if r["content_hash"] in seen_hashes:
            problem(n, "DUPLICATE_HASH", "This hash appears more than once in the chain.")
        seen_hashes.add(r["content_hash"])
        expected_prev = r["content_hash"]

    approvals = conn.execute(
        """SELECT v.version_no, a.content_hash AS approved_hash, v.content_hash AS version_hash
           FROM agreement_approvals a JOIN agreement_versions v ON v.id = a.version_id WHERE a.project_id = ?""",
        (project_id,),
    ).fetchall()
    for a in approvals:
        if a["approved_hash"] != a["version_hash"]:
            problem(a["version_no"], "APPROVAL_HASH_MISMATCH", "An approval references a different hash than its version.")

    return ChainVerification(
        status="invalid" if problems else "verified",
        versions_checked=len(rows),
        head_hash=rows[-1]["content_hash"],
        problems=problems,
        explanation=CHAIN_EXPLANATION,
    )


__all__ = [
    "agreement_status", "approve", "draft_from_version", "freeze", "get_version", "latest_approved",
    "list_approvals", "list_versions", "verify_chain", "IssueOut", "content_hash",
]
