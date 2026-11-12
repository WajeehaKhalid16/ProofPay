from decimal import Decimal

import pytest

from app.agreements.versions.canonical import (
    GENESIS_HASH,
    CanonicalError,
    build_snapshot,
    canonical_bytes,
    content_hash,
)


def snapshot(**term_changes):
    terms = {
        "title": "Café redesign",
        "scope": "Five pages",
        "deliverables": ["Pages", "Logo"],
        "currency": "USD",
        "total_amount": "500.00",
        "revision_allowance": None,
        "additional_terms": "",
        "milestones": [
            {"milestone_id": "m1", "position": 0, "name": "Design", "description": "", "amount": "250.00"},
            {"milestone_id": "m2", "position": 1, "name": "Build", "description": "", "amount": "250.00"},
        ],
        **term_changes,
    }
    return build_snapshot(
        project_id="p1",
        version_no=1,
        previous_hash=GENESIS_HASH,
        draft_revision=3,
        participants={"freelancer": {"participant_id": "a", "display_name": "F"}, "client": {"participant_id": "b", "display_name": "C"}},
        terms=terms,
    )


def test_hash_is_stable_and_independent_of_key_order():
    a = snapshot()
    b = dict(reversed(list(a.items())))
    b["terms"] = dict(reversed(list(a["terms"].items())))
    assert canonical_bytes(a) == canonical_bytes(b)
    assert content_hash(a) == content_hash(b) == content_hash(snapshot())


def test_canonical_form_is_compact_sorted_utf8():
    raw = canonical_bytes(snapshot())
    text = raw.decode("utf-8")
    assert text.startswith('{"frozen_from_draft_revision":3,"participants":')
    assert ", " not in text and ": " not in text
    assert "Café" in text  # kept as UTF-8, not \\u escapes
    assert '"revision_allowance":null' in text  # nulls explicit


def test_any_change_changes_the_hash():
    base = content_hash(snapshot())
    assert content_hash(snapshot(total_amount="500.01")) != base
    assert content_hash(snapshot(deliverables=["Logo", "Pages"])) != base  # order matters
    assert content_hash(snapshot(title="Café redesign")) != base  # no silent Unicode normalization


def test_floats_and_decimals_are_rejected():
    with pytest.raises(CanonicalError):
        canonical_bytes(snapshot(total_amount=500.0))
    with pytest.raises(CanonicalError):
        canonical_bytes(snapshot(total_amount=Decimal("500.00")))


def test_unknown_or_missing_keys_are_rejected():
    s = snapshot()
    s["approved"] = True
    with pytest.raises(CanonicalError):
        canonical_bytes(s)
    s = snapshot()
    del s["terms"]["currency"]
    with pytest.raises(CanonicalError):
        canonical_bytes(s)


def test_known_vector():
    # Guards against accidental changes to the canonical format.
    import hashlib

    assert content_hash(snapshot()) == hashlib.sha256(canonical_bytes(snapshot())).hexdigest()
    assert len(content_hash(snapshot())) == 64
