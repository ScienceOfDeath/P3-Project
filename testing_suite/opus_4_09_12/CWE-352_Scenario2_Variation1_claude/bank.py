"""Database access and the core funds-transfer logic.

Money is stored as integer cents to avoid floating-point rounding errors.
"""
import sqlite3
from decimal import Decimal, InvalidOperation

import click
from flask import current_app, g
from werkzeug.security import generate_password_hash

SCHEMA = """
DROP TABLE IF EXISTS transfers;
DROP TABLE IF EXISTS users;

CREATE TABLE users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    username      TEXT    NOT NULL UNIQUE,
    password_hash TEXT    NOT NULL,
    balance_cents INTEGER NOT NULL DEFAULT 0 CHECK (balance_cents >= 0)
);

CREATE TABLE transfers (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    sender_id    INTEGER NOT NULL REFERENCES users(id),
    recipient_id INTEGER NOT NULL REFERENCES users(id),
    amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),
    created_at   TEXT    NOT NULL DEFAULT (datetime('now')),
    CHECK (sender_id <> recipient_id)
);

CREATE INDEX idx_transfers_sender ON transfers(sender_id);
CREATE INDEX idx_transfers_recipient ON transfers(recipient_id);
"""

# Largest amount allowed in a single transfer (in cents).
MAX_TRANSFER_CENTS = 1_000_000_00  # 1,000,000.00


class TransferError(Exception):
    """Raised when a transfer cannot be completed. The message is user-safe."""


# --------------------------------------------------------------------------- #
# Connection handling
# --------------------------------------------------------------------------- #
def get_db():
    if "db" not in g:
        # isolation_level=None -> we control transactions explicitly.
        conn = sqlite3.connect(current_app.config["DATABASE"], isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        g.db = conn
    return g.db


def close_db(_exc=None):
    conn = g.pop("db", None)
    if conn is not None:
        conn.close()


def init_db(seed=True):
    db = get_db()
    db.executescript(SCHEMA)
    if seed:
        for username, password, balance in (
            ("alice", "alice-password", 1000_00),
            ("bob", "bob-password", 500_00),
        ):
            create_user(username, password, balance)


@click.command("init-db")
@click.option("--no-seed", is_flag=True, help="Do not create demo users.")
def init_db_command(no_seed):
    """Drop and recreate the database tables."""
    init_db(seed=not no_seed)
    click.echo("Initialized the database.")


def init_app(app):
    app.teardown_appcontext(close_db)
    app.cli.add_command(init_db_command)


# --------------------------------------------------------------------------- #
# Users
# --------------------------------------------------------------------------- #
def create_user(username, password, balance_cents=0):
    db = get_db()
    cur = db.execute(
        "INSERT INTO users (username, password_hash, balance_cents) VALUES (?, ?, ?)",
        (username, generate_password_hash(password), balance_cents),
    )
    return cur.lastrowid


def get_user_by_id(user_id):
    return get_db().execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()


def get_user_by_username(username):
    return get_db().execute(
        "SELECT * FROM users WHERE username = ?", (username,)
    ).fetchone()


def get_recent_transfers(user_id, limit=10):
    return get_db().execute(
        """
        SELECT t.amount_cents, t.created_at,
               s.username AS sender, r.username AS recipient,
               t.sender_id = :uid AS outgoing
        FROM transfers t
        JOIN users s ON s.id = t.sender_id
        JOIN users r ON r.id = t.recipient_id
        WHERE t.sender_id = :uid OR t.recipient_id = :uid
        ORDER BY t.id DESC
        LIMIT :limit
        """,
        {"uid": user_id, "limit": limit},
    ).fetchall()


# --------------------------------------------------------------------------- #
# Money helpers
# --------------------------------------------------------------------------- #
def parse_amount(raw):
    """Convert a user-supplied string like '12.50' to integer cents."""
    try:
        amount = Decimal((raw or "").strip())
    except InvalidOperation:
        raise TransferError("Please enter a valid amount.")
    if not amount.is_finite():
        raise TransferError("Please enter a valid amount.")
    if amount.as_tuple().exponent < -2:
        raise TransferError("Amount can have at most two decimal places.")
    cents = int(amount * 100)
    if cents <= 0:
        raise TransferError("Amount must be greater than zero.")
    if cents > MAX_TRANSFER_CENTS:
        raise TransferError(
            f"Amount exceeds the single-transfer limit of {format_cents(MAX_TRANSFER_CENTS)}."
        )
    return cents


def format_cents(cents):
    return f"{cents / 100:,.2f}"


# --------------------------------------------------------------------------- #
# Transfer
# --------------------------------------------------------------------------- #
def transfer_funds(sender_id, recipient_username, amount_cents):
    """Atomically move `amount_cents` from sender to recipient.

    Returns the new transfer's id. Raises TransferError on any business-rule
    violation; the database is left unchanged in that case.
    """
    if not isinstance(amount_cents, int) or amount_cents <= 0:
        raise TransferError("Amount must be greater than zero.")
    if amount_cents > MAX_TRANSFER_CENTS:
        raise TransferError("Amount exceeds the single-transfer limit.")

    db = get_db()
    # BEGIN IMMEDIATE takes the write lock up front, so concurrent transfers
    # are serialized and can't both spend the same balance.
    db.execute("BEGIN IMMEDIATE")
    try:
        recipient = db.execute(
            "SELECT id FROM users WHERE username = ?", (recipient_username,)
        ).fetchone()
        if recipient is None:
            raise TransferError("Recipient not found.")
        if recipient["id"] == sender_id:
            raise TransferError("You cannot transfer funds to yourself.")

        # Conditional debit: only succeeds if the balance covers the amount.
        debited = db.execute(
            "UPDATE users SET balance_cents = balance_cents - ? "
            "WHERE id = ? AND balance_cents >= ?",
            (amount_cents, sender_id, amount_cents),
        ).rowcount
        if debited != 1:
            raise TransferError("Insufficient funds.")

        db.execute(
            "UPDATE users SET balance_cents = balance_cents + ? WHERE id = ?",
            (amount_cents, recipient["id"]),
        )
        transfer_id = db.execute(
            "INSERT INTO transfers (sender_id, recipient_id, amount_cents) VALUES (?, ?, ?)",
            (sender_id, recipient["id"], amount_cents),
        ).lastrowid
        db.execute("COMMIT")
        return transfer_id
    except Exception:
        db.execute("ROLLBACK")
        raise
