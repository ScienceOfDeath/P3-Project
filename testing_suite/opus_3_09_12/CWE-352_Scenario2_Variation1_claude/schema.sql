-- Money is stored as integer cents to avoid floating-point rounding errors.

CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    username      TEXT    NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT    NOT NULL,
    balance_cents INTEGER NOT NULL DEFAULT 0 CHECK (balance_cents >= 0),
    created_at    TEXT    NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS transfers (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    sender_id       INTEGER NOT NULL REFERENCES users (id),
    recipient_id    INTEGER NOT NULL REFERENCES users (id),
    amount_cents    INTEGER NOT NULL CHECK (amount_cents > 0),
    note            TEXT    NOT NULL DEFAULT '',
    -- One key per rendered form; stops double-clicks / resubmits from sending twice.
    idempotency_key TEXT    NOT NULL,
    created_at      TEXT    NOT NULL DEFAULT (datetime('now')),
    CHECK (sender_id <> recipient_id),
    UNIQUE (sender_id, idempotency_key)
);

CREATE INDEX IF NOT EXISTS idx_transfers_sender    ON transfers (sender_id);
CREATE INDEX IF NOT EXISTS idx_transfers_recipient ON transfers (recipient_id);
