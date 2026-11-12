-- Phase 9: Braintree Sandbox payments for gateway-authorized operations.
-- Adds to 0005 without changing existing rows. PayPal columns are untouched.

-- Which provider an operation was (last) sent to. NULL until "Create & send" or "Pay".
ALTER TABLE invoice_operations ADD COLUMN payment_provider TEXT CHECK (payment_provider IN ('paypal', 'braintree'));
ALTER TABLE invoice_operations ADD COLUMN braintree_transaction_id TEXT;
ALTER TABLE invoice_operations ADD COLUMN braintree_status TEXT;
ALTER TABLE invoice_operations ADD COLUMN paid_at TEXT;

-- One Braintree transaction can settle at most one operation.
CREATE UNIQUE INDEX idx_operations_braintree_txn ON invoice_operations (braintree_transaction_id)
    WHERE braintree_transaction_id IS NOT NULL;

-- Append-only record of every answer Braintree gave about an operation: sales
-- (successful, declined or rejected) and later status lookups. Never holds
-- credentials, payment method nonces or full card numbers.
CREATE TABLE braintree_transactions (
    id                      INTEGER PRIMARY KEY AUTOINCREMENT,
    operation_id            TEXT NOT NULL REFERENCES invoice_operations (id),
    project_id              TEXT NOT NULL REFERENCES projects (id),
    decision_id             TEXT NOT NULL REFERENCES gateway_decisions (id),
    kind                    TEXT NOT NULL CHECK (kind IN ('sale', 'lookup', 'reconcile')),
    success                 INTEGER NOT NULL CHECK (success IN (0, 1)),
    transaction_id          TEXT,
    status                  TEXT,
    amount                  TEXT,
    currency                TEXT,
    merchant_account_id     TEXT,
    order_id                TEXT,
    card_type               TEXT,
    card_last4              TEXT,
    processor_response_code TEXT,
    processor_response_text TEXT,
    message                 TEXT NOT NULL DEFAULT '',
    provider_created_at     TEXT,
    actor_id                TEXT REFERENCES participants (id),
    created_at              TEXT NOT NULL
);

CREATE INDEX idx_braintree_transactions_op ON braintree_transactions (operation_id, id);

CREATE TRIGGER trg_braintree_transactions_append_only BEFORE UPDATE ON braintree_transactions
BEGIN
    SELECT RAISE(ABORT, 'braintree transaction records are append-only');
END;

CREATE TRIGGER trg_braintree_transactions_no_delete BEFORE DELETE ON braintree_transactions
BEGIN
    SELECT RAISE(ABORT, 'braintree transaction records are append-only');
END;
