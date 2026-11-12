"""Canonical agreement snapshots and their SHA-256 hashes.

Canonical form (schema "proofpay.agreement.v2"; v1 is identical except that
participants carry no billing_email):
- A JSON object with exactly these keys: schema, project_id, version_no,
  previous_hash, frozen_from_draft_revision, participants, terms.
- Serialized with sorted keys, no insignificant whitespace (separators "," and
  ":"), and non-ASCII characters kept as-is (ensure_ascii=False), then encoded
  as UTF-8.
- Money values are canonical decimal STRINGS with exactly the currency's minor
  units ("500.00", JPY "50000"). Floats are rejected outright.
- Strings are stored exactly as saved in the draft (already trimmed by the API).
  No Unicode normalization is applied, so the hash covers the exact text.
- Nulls are explicit (a missing optional value is JSON null, never omitted).
- Lists keep their order: deliverables as entered, milestones by position.
- No timestamps or other environment-dependent values are hashed. The version's
  creation time is stored next to the snapshot, outside the hash.
- content_hash = hex SHA-256 of the canonical UTF-8 bytes. Because the snapshot
  includes previous_hash, each version commits to the one before it.
- Version 1's previous_hash is GENESIS_HASH (64 zeros).

Approval state is NOT part of the snapshot; approvals are separate append-only
records that reference the version and its hash.
"""

import hashlib
import json
from decimal import Decimal

SCHEMA = "proofpay.agreement.v2"
# v1 snapshots (Phase 3) remain valid; v2 adds each participant's
# billing_email, so the invoice recipient is part of what both parties approve.
SUPPORTED_SCHEMAS = {"proofpay.agreement.v1", "proofpay.agreement.v2"}
GENESIS_HASH = "0" * 64
SNAPSHOT_KEYS = {"schema", "project_id", "version_no", "previous_hash", "frozen_from_draft_revision", "participants", "terms"}
TERM_KEYS = {"title", "scope", "deliverables", "currency", "total_amount", "revision_allowance", "additional_terms", "milestones"}
MILESTONE_KEYS = {"milestone_id", "position", "name", "description", "amount"}


class CanonicalError(ValueError):
    pass


def _reject_floats(value, path="$"):
    if isinstance(value, float):
        raise CanonicalError(f"Floating-point value at {path}; money must be a decimal string.")
    if isinstance(value, Decimal):
        raise CanonicalError(f"Decimal object at {path}; convert to a canonical string first.")
    if isinstance(value, dict):
        for k, v in value.items():
            if not isinstance(k, str):
                raise CanonicalError(f"Non-string key at {path}.")
            _reject_floats(v, f"{path}.{k}")
    elif isinstance(value, list):
        for i, v in enumerate(value):
            _reject_floats(v, f"{path}[{i}]")
    elif value is not None and not isinstance(value, (str, int, bool)):
        raise CanonicalError(f"Unsupported type {type(value).__name__} at {path}.")


def validate_shape(snapshot: dict) -> None:
    if set(snapshot) != SNAPSHOT_KEYS:
        raise CanonicalError("Snapshot keys do not match the canonical schema.")
    if snapshot["schema"] not in SUPPORTED_SCHEMAS:
        raise CanonicalError("Unknown snapshot schema.")
    if set(snapshot["terms"]) != TERM_KEYS:
        raise CanonicalError("Snapshot terms do not match the canonical schema.")
    for m in snapshot["terms"]["milestones"]:
        if set(m) != MILESTONE_KEYS:
            raise CanonicalError("Snapshot milestone does not match the canonical schema.")
    _reject_floats(snapshot)


def canonical_bytes(snapshot: dict) -> bytes:
    validate_shape(snapshot)
    return json.dumps(snapshot, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8")


def content_hash(snapshot: dict) -> str:
    return hashlib.sha256(canonical_bytes(snapshot)).hexdigest()


def terms_from_draft(draft) -> dict:
    """Canonical terms from a DraftOut (amounts are already canonical strings)."""
    return {
        "title": draft.title,
        "scope": draft.scope,
        "deliverables": list(draft.deliverables),
        "currency": draft.currency,
        "total_amount": draft.total_amount,
        "revision_allowance": draft.revision_allowance,
        "additional_terms": draft.additional_terms,
        "milestones": [
            {
                "milestone_id": m.id,
                "position": m.position,
                "name": m.name,
                "description": m.description,
                "amount": m.amount,
            }
            for m in draft.milestones
        ],
    }


def comparable_terms(terms: dict) -> dict:
    """Terms without milestone ids/positions, to detect 'nothing changed'."""
    return {
        **{k: v for k, v in terms.items() if k != "milestones"},
        "milestones": [{k: m[k] for k in ("name", "description", "amount")} for m in terms["milestones"]],
    }


def build_snapshot(
    *, project_id: str, version_no: int, previous_hash: str, draft_revision: int, participants: dict, terms: dict
) -> dict:
    return {
        "schema": SCHEMA,
        "project_id": project_id,
        "version_no": version_no,
        "previous_hash": previous_hash,
        "frozen_from_draft_revision": draft_revision,
        "participants": participants,
        "terms": terms,
    }
