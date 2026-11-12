-- Phase 5 + 6: deterministic Authorization Gateway, append-only decision log,
-- invoice operations (reservations) and PayPal Sandbox bookkeeping.
-- Existing data is not modified.

-- The client's invoice email. Set only by the client's own session. It is
-- frozen into each new agreement version, so the recipient of an invoice is
-- part of what both parties approve.
ALTER TABLE participants ADD COLUMN billing_email TEXT
    CHECK (billing_email IS NULL OR (length(billing_email) BETWEEN 6 AND 254 AND billing_email LIKE '%_@_%._%'));

-- Every gateway decision, ALLOW or BLOCK. Append-only.
CREATE TABLE gateway_decisions (
    id                   TEXT PRIMARY KEY,
    project_id           TEXT NOT NULL REFERENCES projects (id),
    requested_by         TEXT REFERENCES participants (id),
    source               TEXT NOT NULL CHECK (source IN ('participant', 'payment_agent')),
    idempotency_key      TEXT NOT NULL CHECK (length(idempotency_key) BETWEEN 1 AND 100),
    request_json         TEXT NOT NULL CHECK (json_valid(request_json)),
    milestone_id         TEXT,
    amount               TEXT,
    currency             TEXT,
    payee_participant_id TEXT,
    decision             TEXT NOT NULL CHECK (decision IN ('ALLOW', 'BLOCK')),
    reason_code          TEXT NOT NULL,
    reason_codes_json    TEXT NOT NULL CHECK (json_valid(reason_codes_json)),
    explanation          TEXT NOT NULL,
    checks_json          TEXT NOT NULL CHECK (json_valid(checks_json)),
    version_id           TEXT REFERENCES agreement_versions (id),
    version_no           INTEGER,
    content_hash         TEXT,
    duplicate_of         TEXT REFERENCES gateway_decisions (id),
    created_at           TEXT NOT NULL,
    CHECK (decision = 'BLOCK' OR (version_id IS NOT NULL AND content_hash IS NOT NULL AND reason_code = 'AUTHORIZED'))
);

CREATE INDEX idx_decisions_project ON gateway_decisions (project_id, created_at);
-- At most one ALLOW per idempotency key per project: concurrent duplicates
-- cannot both be authorized, even if application logic were bypassed.
CREATE UNIQUE INDEX uq_decisions_allow_key ON gateway_decisions (project_id, idempotency_key) WHERE decision = 'ALLOW';

CREATE TRIGGER trg_decisions_no_update BEFORE UPDATE ON gateway_decisions
BEGIN
    SELECT RAISE(ABORT, 'gateway decisions are append-only');
END;

CREATE TRIGGER trg_decisions_no_delete BEFORE DELETE ON gateway_decisions
BEGIN
    SELECT RAISE(ABORT, 'gateway decisions are append-only');
END;

-- One operation per ALLOW decision. While its state is not FAILED or
-- CANCELLED, its amount is reserved against the milestone and the agreement.
-- Amount, currency, recipient and the version/hash it was authorized under
-- are copied from the approved agreement and never change.
CREATE TABLE invoice_operations (
    id                    TEXT PRIMARY KEY,
    decision_id           TEXT NOT NULL UNIQUE REFERENCES gateway_decisions (id),
    project_id            TEXT NOT NULL REFERENCES projects (id),
    version_id            TEXT NOT NULL REFERENCES agreement_versions (id),
    version_no            INTEGER NOT NULL,
    content_hash          TEXT NOT NULL CHECK (length(content_hash) = 64),
    milestone_id          TEXT NOT NULL,
    milestone_name        TEXT NOT NULL,
    amount                TEXT NOT NULL CHECK (amount NOT GLOB '*[^0-9.]*' AND amount != ''),
    currency              TEXT NOT NULL CHECK (length(currency) = 3),
    recipient_email       TEXT NOT NULL,
    recipient_name        TEXT NOT NULL,
    description           TEXT NOT NULL DEFAULT '',
    invoice_number        TEXT NOT NULL UNIQUE CHECK (length(invoice_number) <= 25),
    state                 TEXT NOT NULL CHECK (state IN
                              ('AUTHORIZED', 'CREATING', 'CREATED', 'SENDING', 'SENT', 'PAID', 'FAILED', 'CANCELLED', 'UNKNOWN')),
    paypal_invoice_id     TEXT UNIQUE,
    paypal_status         TEXT,
    recipient_view_url    TEXT,
    error_code            TEXT,
    error_message         TEXT,
    attempts              INTEGER NOT NULL DEFAULT 0,
    created_at            TEXT NOT NULL,
    paypal_created_at     TEXT,
    sent_at               TEXT,
    last_synced_at        TEXT,
    updated_at            TEXT NOT NULL
);

CREATE INDEX idx_operations_project ON invoice_operations (project_id, milestone_id, state);

CREATE TRIGGER trg_operations_terms_immutable
BEFORE UPDATE OF decision_id, project_id, version_id, version_no, content_hash, milestone_id, amount, currency,
                 recipient_email, invoice_number, created_at ON invoice_operations
BEGIN
    SELECT RAISE(ABORT, 'authorized invoice terms are immutable');
END;

CREATE TRIGGER trg_operations_no_delete BEFORE DELETE ON invoice_operations
BEGIN
    SELECT RAISE(ABORT, 'invoice operations cannot be deleted');
END;

-- Append-only history of every operation state change and PayPal call outcome.
CREATE TABLE invoice_operation_events (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    operation_id TEXT NOT NULL REFERENCES invoice_operations (id),
    from_state   TEXT,
    to_state     TEXT NOT NULL,
    event        TEXT NOT NULL,
    detail       TEXT NOT NULL DEFAULT '',
    actor_id     TEXT REFERENCES participants (id),
    created_at   TEXT NOT NULL
);

CREATE INDEX idx_operation_events ON invoice_operation_events (operation_id, id);

CREATE TRIGGER trg_operation_events_append_only BEFORE UPDATE ON invoice_operation_events
BEGIN
    SELECT RAISE(ABORT, 'operation events are append-only');
END;

CREATE TRIGGER trg_operation_events_no_delete BEFORE DELETE ON invoice_operation_events
BEGIN
    SELECT RAISE(ABORT, 'operation events are append-only');
END;

-- Verified PayPal webhook events, recorded once (duplicate deliveries ignored).
CREATE TABLE paypal_webhook_events (
    event_id     TEXT PRIMARY KEY,
    event_type   TEXT NOT NULL,
    resource_id  TEXT,
    operation_id TEXT REFERENCES invoice_operations (id),
    outcome      TEXT NOT NULL,
    received_at  TEXT NOT NULL
);
