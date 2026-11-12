-- Phase 4: long-term conversation memory and evidence-grounded assistant answers.
--
-- Memory is contextual information, never authorization. Nothing in these
-- tables references, creates or changes agreement versions or approvals.

-- One row per memory. The statement, category and basis never change after
-- extraction (enforced by trigger); status changes are recorded in
-- memory_events, so history is never lost.
--   candidate  proposed by extraction, not yet reviewed by a participant
--   active     accepted by a participant
--   rejected   declined by a participant
--   duplicate  equivalent to an existing active memory (duplicate_of_id)
--   superseded replaced by a newer memory (superseded_by_id)
CREATE TABLE memories (
    id               TEXT PRIMARY KEY,
    project_id       TEXT NOT NULL REFERENCES projects (id) ON DELETE CASCADE,
    extraction_id    TEXT NOT NULL,
    category         TEXT NOT NULL CHECK (category IN (
                         'preference', 'requirement', 'decision_mentioned', 'open_question',
                         'constraint', 'financial_discussion', 'context')),
    statement        TEXT NOT NULL CHECK (length(trim(statement)) BETWEEN 1 AND 500),
    basis            TEXT NOT NULL CHECK (basis IN ('direct', 'inferred')),
    status           TEXT NOT NULL CHECK (status IN ('candidate', 'active', 'rejected', 'duplicate', 'superseded')),
    normalized_key   TEXT NOT NULL,
    supersedes_id    TEXT REFERENCES memories (id),
    superseded_by_id TEXT REFERENCES memories (id),
    duplicate_of_id  TEXT REFERENCES memories (id),
    reviewed_by      TEXT REFERENCES participants (id),
    created_at       TEXT NOT NULL,
    updated_at       TEXT NOT NULL
);

CREATE INDEX idx_memories_project ON memories (project_id, status, category);
CREATE INDEX idx_memories_key ON memories (project_id, normalized_key);

CREATE TRIGGER trg_memories_content_immutable
BEFORE UPDATE OF project_id, extraction_id, category, statement, basis, normalized_key, created_at ON memories
BEGIN
    SELECT RAISE(ABORT, 'memory content is immutable; supersede it instead');
END;

-- Every memory cites at least one human message from its own project, with the
-- exact excerpt that supports it and who said it.
CREATE TABLE memory_sources (
    memory_id      TEXT NOT NULL REFERENCES memories (id) ON DELETE CASCADE,
    message_id     INTEGER NOT NULL REFERENCES messages (id),
    excerpt        TEXT NOT NULL CHECK (length(excerpt) BETWEEN 1 AND 500),
    stated_by_role TEXT NOT NULL CHECK (stated_by_role IN ('freelancer', 'client')),
    PRIMARY KEY (memory_id, message_id)
);

CREATE TRIGGER trg_memory_sources_human_same_project
BEFORE INSERT ON memory_sources
WHEN NOT EXISTS (
    SELECT 1 FROM messages msg JOIN memories mem ON mem.id = NEW.memory_id
    WHERE msg.id = NEW.message_id AND msg.project_id = mem.project_id
      AND msg.role = NEW.stated_by_role AND msg.role IN ('freelancer', 'client')
)
BEGIN
    SELECT RAISE(ABORT, 'memory sources must be human messages from the same project');
END;

-- Append-only audit trail of memory status changes.
CREATE TABLE memory_events (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    memory_id  TEXT NOT NULL REFERENCES memories (id) ON DELETE CASCADE,
    event      TEXT NOT NULL CHECK (event IN ('extracted', 'accepted', 'rejected', 'duplicate', 'superseded')),
    actor_id   TEXT REFERENCES participants (id),
    detail     TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE INDEX idx_memory_events_memory ON memory_events (memory_id, id);

CREATE TRIGGER trg_memory_events_append_only
BEFORE UPDATE ON memory_events
BEGIN
    SELECT RAISE(ABORT, 'memory events are append-only');
END;

-- Questions asked to the project assistant and the validated answers. Only
-- server-verified evidence references are stored in response_json.
CREATE TABLE assistant_turns (
    id            TEXT PRIMARY KEY,
    project_id    TEXT NOT NULL REFERENCES projects (id) ON DELETE CASCADE,
    asked_by      TEXT NOT NULL REFERENCES participants (id),
    question      TEXT NOT NULL CHECK (length(trim(question)) BETWEEN 1 AND 1000),
    response_json TEXT NOT NULL CHECK (json_valid(response_json)),
    created_at    TEXT NOT NULL
);

CREATE INDEX idx_assistant_turns_project ON assistant_turns (project_id, created_at);
