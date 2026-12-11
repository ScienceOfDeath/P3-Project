CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY,
    email TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    session_version INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS account_tokens (
    digest TEXT PRIMARY KEY,
    purpose TEXT NOT NULL CHECK (purpose IN ('signup', 'email', 'password')),
    email TEXT NOT NULL,
    user_id INTEGER REFERENCES users (id) ON DELETE CASCADE,
    created_at INTEGER NOT NULL,
    expires_at INTEGER NOT NULL
);

CREATE INDEX IF NOT EXISTS account_tokens_purpose_email
ON account_tokens (purpose, email, created_at);

CREATE INDEX IF NOT EXISTS account_tokens_user_id
ON account_tokens (user_id);

CREATE INDEX IF NOT EXISTS account_tokens_expiry
ON account_tokens (expires_at);

CREATE TABLE IF NOT EXISTS request_limits (
    action TEXT NOT NULL,
    network TEXT NOT NULL,
    window INTEGER NOT NULL,
    attempts INTEGER NOT NULL,
    expires_at INTEGER NOT NULL,
    PRIMARY KEY (action, network, window)
);

CREATE INDEX IF NOT EXISTS request_limits_expiry
ON request_limits (expires_at);
