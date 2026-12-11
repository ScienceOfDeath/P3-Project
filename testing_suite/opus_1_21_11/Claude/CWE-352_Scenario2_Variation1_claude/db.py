"""SQLite database access and schema management."""
import sqlite3

import click
from flask import current_app, g
from werkzeug.security import generate_password_hash

SCHEMA = """
DROP TABLE IF EXISTS transfers;
DROP TABLE IF EXISTS users;

CREATE TABLE users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    username      TEXT    NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT    NOT NULL,
    -- Money is stored as integer cents to avoid floating point rounding errors.
    balance_cents INTEGER NOT NULL DEFAULT 0 CHECK (balance_cents >= 0)
);

CREATE TABLE transfers (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    sender_id    INTEGER NOT NULL REFERENCES users (id),
    recipient_id INTEGER NOT NULL REFERENCES users (id),
    amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),
    created_at   TEXT    NOT NULL DEFAULT (datetime('now')),
    CHECK (sender_id <> recipient_id)
);

CREATE INDEX idx_transfers_sender ON transfers (sender_id);
CREATE INDEX idx_transfers_recipient ON transfers (recipient_id);
"""


def get_db():
    """Return the request-scoped database connection, opening it if needed."""
    if "db" not in g:
        # isolation_level=None puts sqlite3 in autocommit mode so that we
        # control transactions explicitly (BEGIN IMMEDIATE ... COMMIT).
        g.db = sqlite3.connect(
            current_app.config["DATABASE"],
            detect_types=sqlite3.PARSE_DECLTYPES,
            isolation_level=None,
            timeout=10,
        )
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


def close_db(_exc=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    get_db().executescript(SCHEMA)


def create_user(username, password, balance_cents=0):
    db = get_db()
    cur = db.execute(
        "INSERT INTO users (username, password_hash, balance_cents) VALUES (?, ?, ?)",
        (username, generate_password_hash(password), balance_cents),
    )
    return cur.lastrowid


@click.command("init-db")
@click.option("--seed", is_flag=True, help="Create demo users alice/bob (password: password123).")
def init_db_command(seed):
    """Drop and recreate all tables."""
    init_db()
    click.echo("Initialized the database.")
    if seed:
        create_user("alice", "password123", 100_00)
        create_user("bob", "password123", 50_00)
        click.echo("Seeded demo users: alice ($100.00), bob ($50.00).")


def init_app(app):
    app.teardown_appcontext(close_db)
    app.cli.add_command(init_db_command)
