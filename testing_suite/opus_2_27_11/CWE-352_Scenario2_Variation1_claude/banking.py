"""Core money-movement logic, independent of Flask request handling."""
import re
import sqlite3
from decimal import Decimal

MAX_NOTE_LENGTH = 140
_AMOUNT_RE = re.compile(r"^\d{1,12}(\.\d{1,2})?$")


class TransferError(Exception):
    """A transfer was rejected. The message is safe to show to the user."""


def parse_amount(raw: str) -> int:
    """Convert user input such as "25" or "25.50" into integer cents."""
    raw = (raw or "").strip()
    if not _AMOUNT_RE.match(raw):
        raise TransferError("Enter a valid amount with at most 2 decimals, e.g. 25.00.")
    cents = int(Decimal(raw) * 100)
    if cents <= 0:
        raise TransferError("Amount must be greater than zero.")
    return cents


def format_cents(cents: int) -> str:
    """Format integer cents as e.g. "1,234.56" without going through floats."""
    sign = "-" if cents < 0 else ""
    whole, frac = divmod(abs(cents), 100)
    return f"{sign}{whole:,}.{frac:02d}"


def transfer_funds(
    conn: sqlite3.Connection,
    sender_id: int,
    recipient_username: str,
    amount_cents: int,
    request_id: str,
    note: str = "",
    limit_cents: int | None = None,
) -> int:
    """Move ``amount_cents`` from the sender to the recipient atomically.

    Either the debit, the credit and the transfer record all happen, or none of
    them do. Returns the new transfer's id; raises TransferError on rejection.

    ``conn`` must be in autocommit mode (isolation_level=None) so that this
    function controls the transaction.
    """
    note = (note or "").strip()
    recipient_username = (recipient_username or "").strip()

    if not isinstance(amount_cents, int) or amount_cents <= 0:
        raise TransferError("Amount must be greater than zero.")
    if limit_cents is not None and amount_cents > limit_cents:
        raise TransferError(f"The maximum per transfer is {format_cents(limit_cents)}.")
    if len(note) > MAX_NOTE_LENGTH:
        raise TransferError(f"Note must be at most {MAX_NOTE_LENGTH} characters.")
    if not recipient_username:
        raise TransferError("Enter a recipient.")
    if not request_id:
        raise TransferError("Invalid form submission, please try again.")

    # BEGIN IMMEDIATE takes the write lock up front, so the balance check and
    # the debit cannot interleave with another concurrent transfer.
    conn.execute("BEGIN IMMEDIATE")
    try:
        recipient = conn.execute(
            "SELECT id FROM users WHERE username = ?", (recipient_username,)
        ).fetchone()
        if recipient is None:
            raise TransferError("Recipient not found.")
        if recipient["id"] == sender_id:
            raise TransferError("You cannot transfer funds to yourself.")

        duplicate = conn.execute(
            "SELECT 1 FROM transfers WHERE sender_id = ? AND request_id = ?",
            (sender_id, request_id),
        ).fetchone()
        if duplicate:
            raise TransferError("This transfer has already been submitted.")

        # Conditional debit: only succeeds if the sender has enough money.
        debit = conn.execute(
            "UPDATE users SET balance_cents = balance_cents - ? "
            "WHERE id = ? AND balance_cents >= ?",
            (amount_cents, sender_id, amount_cents),
        )
        if debit.rowcount != 1:
            raise TransferError("Insufficient funds.")

        conn.execute(
            "UPDATE users SET balance_cents = balance_cents + ? WHERE id = ?",
            (amount_cents, recipient["id"]),
        )
        cur = conn.execute(
            "INSERT INTO transfers (sender_id, recipient_id, amount_cents, note, request_id) "
            "VALUES (?, ?, ?, ?, ?)",
            (sender_id, recipient["id"], amount_cents, note, request_id),
        )
        conn.execute("COMMIT")
        return cur.lastrowid
    except BaseException:
        conn.execute("ROLLBACK")
        raise


def get_transfer_history(conn: sqlite3.Connection, user_id: int, limit: int = 20):
    """Return the user's most recent sent and received transfers."""
    return conn.execute(
        """
        SELECT t.id, t.amount_cents, t.note, t.created_at,
               t.sender_id = :uid AS outgoing,
               s.username AS sender, r.username AS recipient
        FROM transfers t
        JOIN users s ON s.id = t.sender_id
        JOIN users r ON r.id = t.recipient_id
        WHERE t.sender_id = :uid OR t.recipient_id = :uid
        ORDER BY t.id DESC
        LIMIT :limit
        """,
        {"uid": user_id, "limit": limit},
    ).fetchall()
