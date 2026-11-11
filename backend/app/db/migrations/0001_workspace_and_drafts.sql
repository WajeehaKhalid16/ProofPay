-- Phase 2: shared workspace, persistent conversation, editable agreement drafts.
--
-- Money is stored as canonical decimal TEXT (for example '250.00'), never REAL,
-- so values round-trip exactly into Python Decimal.
-- There are deliberately no approval, version, hash, invoice or decision tables
-- here: a draft carries no payment authority.

CREATE TABLE projects (
    id              TEXT PRIMARY KEY,
    title           TEXT NOT NULL CHECK (length(trim(title)) BETWEEN 1 AND 200),
    description     TEXT NOT NULL DEFAULT '' CHECK (length(description) <= 5000),
    freelancer_name TEXT NOT NULL CHECK (length(trim(freelancer_name)) BETWEEN 1 AND 100),
    client_name     TEXT NOT NULL CHECK (length(trim(client_name)) BETWEEN 1 AND 100),
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL
);

-- INTEGER AUTOINCREMENT ids give a strict insertion order, so chronological
-- retrieval never depends on timestamp resolution.
CREATE TABLE messages (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id  TEXT NOT NULL REFERENCES projects (id) ON DELETE CASCADE,
    role        TEXT NOT NULL CHECK (role IN ('freelancer', 'client', 'assistant')),
    content     TEXT NOT NULL CHECK (length(trim(content)) BETWEEN 1 AND 4000),
    created_at  TEXT NOT NULL
);

CREATE INDEX idx_messages_project ON messages (project_id, id);

-- One editable draft per project. status can only ever be 'draft' in this
-- schema; approval and frozen versions arrive in a later phase as new tables.
CREATE TABLE agreement_drafts (
    project_id         TEXT PRIMARY KEY REFERENCES projects (id) ON DELETE CASCADE,
    status             TEXT NOT NULL DEFAULT 'draft' CHECK (status = 'draft'),
    origin             TEXT NOT NULL DEFAULT 'manual' CHECK (origin IN ('manual', 'ai_assisted')),
    title              TEXT NOT NULL DEFAULT '' CHECK (length(title) <= 200),
    scope              TEXT NOT NULL DEFAULT '' CHECK (length(scope) <= 5000),
    deliverables_json  TEXT NOT NULL DEFAULT '[]' CHECK (json_valid(deliverables_json) AND json_type(deliverables_json) = 'array'),
    currency           TEXT CHECK (currency IS NULL OR (length(currency) = 3 AND currency = upper(currency))),
    total_amount       TEXT,
    revision_allowance INTEGER CHECK (revision_allowance IS NULL OR revision_allowance BETWEEN 0 AND 100),
    additional_terms   TEXT NOT NULL DEFAULT '' CHECK (length(additional_terms) <= 5000),
    created_at         TEXT NOT NULL,
    updated_at         TEXT NOT NULL
);

-- Milestone currency is not stored: it is always the draft's currency, which
-- avoids two sources of truth.
CREATE TABLE agreement_milestones (
    id          TEXT PRIMARY KEY,
    project_id  TEXT NOT NULL REFERENCES agreement_drafts (project_id) ON DELETE CASCADE,
    position    INTEGER NOT NULL CHECK (position >= 0),
    name        TEXT NOT NULL CHECK (length(trim(name)) BETWEEN 1 AND 200),
    description TEXT NOT NULL DEFAULT '' CHECK (length(description) <= 2000),
    amount      TEXT,
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);

CREATE INDEX idx_milestones_project ON agreement_milestones (project_id, position);
