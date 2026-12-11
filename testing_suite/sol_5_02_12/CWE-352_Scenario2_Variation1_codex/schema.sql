BEGIN IMMEDIATE;

CREATE TABLE IF NOT EXISTS accounts (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    balance_cents INTEGER NOT NULL
        CHECK (typeof(balance_cents) = 'integer' AND balance_cents >= 0)
);

CREATE TABLE IF NOT EXISTS transfers (
    id INTEGER PRIMARY KEY,
    sender_id INTEGER NOT NULL REFERENCES accounts(id),
    recipient_id INTEGER NOT NULL REFERENCES accounts(id),
    amount_cents INTEGER NOT NULL
        CHECK (typeof(amount_cents) = 'integer' AND amount_cents > 0),
    request_id TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CHECK (sender_id <> recipient_id),
    UNIQUE (sender_id, request_id)
);

INSERT OR IGNORE INTO accounts (id, name, balance_cents) VALUES
    (1, 'Demo checking', 100000),
    (2, 'Demo savings', 25000),
    (3, 'Demo recipient', 5000);

PRAGMA user_version = 1;
COMMIT;
