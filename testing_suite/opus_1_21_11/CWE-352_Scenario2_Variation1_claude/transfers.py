"""Business logic for moving money between accounts."""
from decimal import Decimal, InvalidOperation

from db import get_db

# Upper bound for a single transfer, in cents ($10,000.00).
MAX_TRANSFER_CENTS = 10_000_00


class TransferError(Exception):
    """Raised when a transfer cannot be performed. The message is safe to show users."""


def parse_amount(raw):
    """Convert a user-supplied amount like "12.50" into integer cents.

    Rejects non-numeric input, NaN/Infinity, more than two decimal places,
    non-positive values and values above MAX_TRANSFER_CENTS.
    """
    try:
        amount = Decimal((raw or "").strip())
    except InvalidOperation:
        raise TransferError("Please enter a valid amount.") from None

    if not amount.is_finite():
        raise TransferError("Please enter a valid amount.")
    if amount.as_tuple().exponent < -2:
        raise TransferError("Amounts can have at most two decimal places.")

    cents = int(amount * 100)
    if cents <= 0:
        raise TransferError("Amount must be greater than zero.")
    if cents > MAX_TRANSFER_CENTS:
        raise TransferError(f"The maximum transfer is {format_cents(MAX_TRANSFER_CENTS)}.")
    return cents


def format_cents(cents):
    return f"${cents / 100:,.2f}"


def transfer_funds(sender_id, recipient_username, amount_cents):
    """Atomically move ``amount_cents`` from ``sender_id`` to ``recipient_username``.

    ``sender_id`` must come from the authenticated session, never from the
    request body. Returns the id of the new transfer record.
    """
    if not isinstance(amount_cents, int) or isinstance(amount_cents, bool) or amount_cents <= 0:
        raise TransferError("Amount must be greater than zero.")

    db = get_db()
    # BEGIN IMMEDIATE takes the write lock up front, so two concurrent
    # transfers cannot both read the same balance and overdraw the account.
    db.execute("BEGIN IMMEDIATE")
    try:
        recipient = db.execute(
            "SELECT id FROM users WHERE username = ?", ((recipient_username or "").strip(),)
        ).fetchone()
        if recipient is None:
            raise TransferError("Recipient not found.")
        if recipient["id"] == sender_id:
            raise TransferError("You cannot transfer money to yourself.")

        # Conditional debit: only succeeds if the sender has enough funds.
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
    except BaseException:
        db.execute("ROLLBACK")
        raise


def recent_transfers(user_id, limit=20):
    return get_db().execute(
        """
        SELECT t.created_at, t.amount_cents,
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
