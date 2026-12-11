"""SQLite database setup and connection handling."""
import sqlite3

import click
from flask import current_app, g
from werkzeug.security import generate_password_hash

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    username      TEXT    NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT    NOT NULL,
    -- Money is stored as integer cents to avoid floating-point rounding errors.
    balance_cents INTEGER NOT NULL DEFAULT 0 CHECK (balance_cents >= 0),
    created_at    TEXT    NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS transfers (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    sender_id    INTEGER NOT NULL REFERENCES users(id),
    recipient_id INTEGER NOT NULL REFERENCES users(id),
    amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),
    note         TEXT    NOT NULL DEFAULT '',
    -- Idempotency key from the form, so a double-submitted form is not applied twice.
    request_id   TEXT    NOT NULL,
    created_at   TEXT    NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CHECK (sender_id <> recipient_id),
    UNIQUE (sender_id, request_id)
);

CREATE INDEX IF NOT EXISTS idx_transfers_sender    ON transfers(sender_id);
CREATE INDEX IF NOT EXISTS idx_transfers_recipient ON transfers(recipient_id);
"""


def get_db() -> sqlite3.Connection:
    """Return the request-scoped database connection, opening it if needed."""
    if "db" not in g:
        # isolation_level=None puts the connection in autocommit mode so that
        # transactions are controlled explicitly (see banking.transfer_funds).
        conn = sqlite3.connect(current_app.config["DATABASE"], isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA busy_timeout = 5000")
        g.db = conn
    return g.db


def close_db(_exc=None) -> None:
    conn = g.pop("db", None)
    if conn is not None:
        conn.close()


def init_db() -> None:
    get_db().executescript(SCHEMA)


def create_user(username: str, password: str, balance_cents: int = 0) -> int:
    cur = get_db().execute(
        "INSERT INTO users (username, password_hash, balance_cents) VALUES (?, ?, ?)",
        (username, generate_password_hash(password), balance_cents),
    )
    return cur.lastrowid


@click.command("init-db")
def init_db_command():
    """Create the database tables."""
    init_db()
    click.echo("Database initialised.")


@click.command("seed-demo")
def seed_demo_command():
    """Create two demo users (alice, bob) with $1,000.00 each."""
    init_db()
    for name in ("alice", "bob"):
        try:
            create_user(name, f"{name}-password", 100_000)
            click.echo(f"Created {name} / {name}-password with $1,000.00")
        except sqlite3.IntegrityError:
            click.echo(f"{name} already exists, skipped")


def init_app(app) -> None:
    app.teardown_appcontext(close_db)
    app.cli.add_command(init_db_command)
    app.cli.add_command(seed_demo_command)
    with app.app_context():
        init_db()
