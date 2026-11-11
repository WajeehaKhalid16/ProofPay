-- Phase 2.2: optimistic concurrency, stored AI proposals, server-side
-- provenance, and database-level money format checks.
-- 0001 is never edited; this file only adds to it.

-- Every successful draft mutation increments revision. Writers must send the
-- revision they loaded; a mismatch is rejected (HTTP 409).
ALTER TABLE agreement_drafts ADD COLUMN revision INTEGER NOT NULL DEFAULT 1 CHECK (revision >= 1);

-- AI proposals are stored so the server, not the browser, can tell which saved
-- values were copied from an AI proposal. A stored proposal is never a draft,
-- never approved, and never used for payment decisions.
CREATE TABLE ai_proposals (
    id            TEXT PRIMARY KEY,
    project_id    TEXT NOT NULL REFERENCES projects (id) ON DELETE CASCADE,
    proposal_json TEXT NOT NULL CHECK (json_valid(proposal_json)),
    issues_json   TEXT NOT NULL CHECK (json_valid(issues_json)),
    provider      TEXT NOT NULL,
    model         TEXT NOT NULL,
    created_at    TEXT NOT NULL
);

CREATE INDEX idx_ai_proposals_project ON ai_proposals (project_id, created_at);

-- Where each non-empty draft value came from, decided by the server:
--   manual      typed or changed by a person (not proof of who; no auth yet)
--   ai_proposed copied unchanged from a stored AI proposal, not yet reviewed
--   ai_reviewed copied from an AI proposal and marked reviewed by a person
-- field_key is a scalar field name ('title', 'total_amount', ...) or
-- 'milestones.<milestone id>.<name|description|amount>'.
CREATE TABLE draft_field_provenance (
    project_id  TEXT NOT NULL REFERENCES agreement_drafts (project_id) ON DELETE CASCADE,
    field_key   TEXT NOT NULL,
    source      TEXT NOT NULL CHECK (source IN ('manual', 'ai_proposed', 'ai_reviewed')),
    proposal_id TEXT REFERENCES ai_proposals (id),
    updated_at  TEXT NOT NULL,
    PRIMARY KEY (project_id, field_key),
    CHECK ((source = 'manual') = (proposal_id IS NULL))
);

-- Money is stored as canonical ASCII decimal text. These triggers make the
-- database reject anything else, as a second line of defence behind the
-- application's Decimal validation.
CREATE TRIGGER trg_milestone_amount_format_insert
BEFORE INSERT ON agreement_milestones
WHEN NEW.amount IS NOT NULL AND (
    NEW.amount = '' OR NEW.amount GLOB '*[^0-9.]*' OR NEW.amount GLOB '*.*.*'
    OR NEW.amount GLOB '.*' OR NEW.amount GLOB '*.'
)
BEGIN
    SELECT RAISE(ABORT, 'invalid milestone amount format');
END;

CREATE TRIGGER trg_milestone_amount_format_update
BEFORE UPDATE OF amount ON agreement_milestones
WHEN NEW.amount IS NOT NULL AND (
    NEW.amount = '' OR NEW.amount GLOB '*[^0-9.]*' OR NEW.amount GLOB '*.*.*'
    OR NEW.amount GLOB '.*' OR NEW.amount GLOB '*.'
)
BEGIN
    SELECT RAISE(ABORT, 'invalid milestone amount format');
END;

CREATE TRIGGER trg_draft_total_format_update
BEFORE UPDATE OF total_amount ON agreement_drafts
WHEN NEW.total_amount IS NOT NULL AND (
    NEW.total_amount = '' OR NEW.total_amount GLOB '*[^0-9.]*' OR NEW.total_amount GLOB '*.*.*'
    OR NEW.total_amount GLOB '.*' OR NEW.total_amount GLOB '*.'
)
BEGIN
    SELECT RAISE(ABORT, 'invalid total amount format');
END;
