-- Phase 3: demo identities and sessions, frozen agreement versions with a
-- SHA-256 hash chain, and append-only bilateral approvals.
-- Existing Phase 2 data is not modified, except that each existing project gets
-- its two participants (from its stored names) and existing messages keep a
-- NULL participant (they were posted before identities existed).

-- One freelancer and one client per project. The access key is a random secret
-- shown once; only its SHA-256 hash is stored. Projects created before this
-- migration have no key until one is issued with the local CLI.
CREATE TABLE participants (
    id                   TEXT PRIMARY KEY,
    project_id           TEXT NOT NULL REFERENCES projects (id) ON DELETE CASCADE,
    role                 TEXT NOT NULL CHECK (role IN ('freelancer', 'client')),
    display_name         TEXT NOT NULL CHECK (length(trim(display_name)) BETWEEN 1 AND 100),
    access_key_hash      TEXT UNIQUE CHECK (access_key_hash IS NULL OR length(access_key_hash) = 64),
    access_key_issued_at TEXT,
    created_at           TEXT NOT NULL,
    UNIQUE (project_id, role)
);

INSERT INTO participants (id, project_id, role, display_name, created_at)
SELECT lower(hex(randomblob(16))), id, 'freelancer', freelancer_name, created_at FROM projects;

INSERT INTO participants (id, project_id, role, display_name, created_at)
SELECT lower(hex(randomblob(16))), id, 'client', client_name, created_at FROM projects;

-- Server-side sessions. Only the SHA-256 hash of the bearer token is stored.
CREATE TABLE sessions (
    token_hash     TEXT PRIMARY KEY CHECK (length(token_hash) = 64),
    participant_id TEXT NOT NULL REFERENCES participants (id) ON DELETE CASCADE,
    created_at     TEXT NOT NULL,
    expires_at     TEXT NOT NULL,
    revoked_at     TEXT
);

CREATE INDEX idx_sessions_participant ON sessions (participant_id);

-- Who posted each message (NULL for assistant notes and pre-Phase-3 messages).
ALTER TABLE messages ADD COLUMN participant_id TEXT REFERENCES participants (id);

CREATE TRIGGER trg_messages_participant_matches
BEFORE INSERT ON messages
WHEN NEW.participant_id IS NOT NULL AND NOT EXISTS (
    SELECT 1 FROM participants p
    WHERE p.id = NEW.participant_id AND p.project_id = NEW.project_id AND p.role = NEW.role
)
BEGIN
    SELECT RAISE(ABORT, 'message participant does not match project and role');
END;

-- Frozen agreement versions. snapshot_json is the canonical JSON that was
-- hashed; content_hash = SHA-256 of its UTF-8 bytes. The snapshot itself
-- contains previous_hash, so each version commits to its predecessor.
CREATE TABLE agreement_versions (
    id             TEXT PRIMARY KEY,
    project_id     TEXT NOT NULL REFERENCES projects (id) ON DELETE CASCADE,
    version_no     INTEGER NOT NULL CHECK (version_no >= 1),
    snapshot_json  TEXT NOT NULL CHECK (json_valid(snapshot_json)),
    content_hash   TEXT NOT NULL CHECK (length(content_hash) = 64),
    previous_hash  TEXT NOT NULL CHECK (length(previous_hash) = 64),
    draft_revision INTEGER NOT NULL CHECK (draft_revision >= 1),
    frozen_by      TEXT NOT NULL REFERENCES participants (id),
    created_at     TEXT NOT NULL,
    UNIQUE (project_id, version_no),
    UNIQUE (content_hash)
);

CREATE INDEX idx_versions_project ON agreement_versions (project_id, version_no);

-- Frozen versions are append-only at the database level too.
CREATE TRIGGER trg_versions_no_update
BEFORE UPDATE ON agreement_versions
BEGIN
    SELECT RAISE(ABORT, 'agreement versions are append-only');
END;

CREATE TRIGGER trg_versions_no_delete
BEFORE DELETE ON agreement_versions
BEGIN
    SELECT RAISE(ABORT, 'agreement versions are append-only');
END;

-- Approvals are linked to one exact version and its hash. One per role and one
-- per participant per version; append-only (no edit, no delete, no withdrawal).
CREATE TABLE agreement_approvals (
    id             TEXT PRIMARY KEY,
    version_id     TEXT NOT NULL REFERENCES agreement_versions (id),
    project_id     TEXT NOT NULL REFERENCES projects (id),
    participant_id TEXT NOT NULL REFERENCES participants (id),
    role           TEXT NOT NULL CHECK (role IN ('freelancer', 'client')),
    content_hash   TEXT NOT NULL CHECK (length(content_hash) = 64),
    created_at     TEXT NOT NULL,
    UNIQUE (version_id, role),
    UNIQUE (version_id, participant_id)
);

CREATE INDEX idx_approvals_version ON agreement_approvals (version_id);

CREATE TRIGGER trg_approvals_consistent
BEFORE INSERT ON agreement_approvals
WHEN NOT EXISTS (
    SELECT 1 FROM participants p
    WHERE p.id = NEW.participant_id AND p.project_id = NEW.project_id AND p.role = NEW.role
) OR NOT EXISTS (
    SELECT 1 FROM agreement_versions v
    WHERE v.id = NEW.version_id AND v.project_id = NEW.project_id AND v.content_hash = NEW.content_hash
)
BEGIN
    SELECT RAISE(ABORT, 'approval does not match its participant, project or version hash');
END;

CREATE TRIGGER trg_approvals_no_update
BEFORE UPDATE ON agreement_approvals
BEGIN
    SELECT RAISE(ABORT, 'approvals are append-only');
END;

CREATE TRIGGER trg_approvals_no_delete
BEFORE DELETE ON agreement_approvals
BEGIN
    SELECT RAISE(ABORT, 'approvals are append-only');
END;
