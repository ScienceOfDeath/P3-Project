from decimal import Decimal, InvalidOperation
from typing import Union

from sqlalchemy import update

from models import Transaction, User, db

MAX_TRANSFER_CENTS = 100_000_000  # $1,000,000.00 safety cap per transfer


class TransferError(Exception):
    """Base exception for fund transfer failures."""


class InvalidAmountError(TransferError):
    """Raised when the transfer amount is malformed, non-positive, or out of range."""


class RecipientNotFoundError(TransferError):
    """Raised when the target recipient does not exist."""


class SelfTransferError(TransferError):
    """Raised when a user attempts to transfer funds to themselves."""


class InsufficientFundsError(TransferError):
    """Raised when the sender does not have enough balance to cover the transfer."""


def parse_amount_to_cents(amount: Union[str, int, Decimal]) -> int:
    """Parse a currency amount into exact integer cents.

    Rejects floats (to avoid binary floating-point rounding bugs), non-finite
    values, non-positive values, and values with more than two decimal places.
    """
    if isinstance(amount, float):
        raise InvalidAmountError("Amount must be provided as a string, int, or Decimal.")

    try:
        dec_amount = Decimal(str(amount).strip())
    except (InvalidOperation, AttributeError) as exc:
        raise InvalidAmountError("Invalid transfer amount format.") from exc

    if not dec_amount.is_finite():
        raise InvalidAmountError("Transfer amount must be a finite number.")

    if dec_amount <= 0:
        raise InvalidAmountError("Transfer amount must be greater than zero.")

    exponent = dec_amount.as_tuple().exponent
    if isinstance(exponent, int) and exponent < -2:
        raise InvalidAmountError("Transfer amount cannot have more than two decimal places.")

    cents = int(dec_amount * 100)
    if cents <= 0:
        raise InvalidAmountError("Transfer amount must be at least $0.01.")

    if cents > MAX_TRANSFER_CENTS:
        raise InvalidAmountError("Transfer amount exceeds the maximum allowed limit.")

    return cents


def transfer_funds(
    sender_id: int,
    recipient_username: str,
    amount: Union[str, int, Decimal],
    description: str = "",
) -> Transaction:
    """Atomically transfer funds from sender to recipient and record a Transaction.

    Uses a conditional SQL UPDATE on the sender's balance inside a single
    database transaction to prevent overdrafts and TOCTOU race conditions.
    """
    amount_cents = parse_amount_to_cents(amount)

    clean_recipient = (recipient_username or "").strip()
    if not clean_recipient:
        raise RecipientNotFoundError("Recipient username is required.")

    clean_description = (description or "").strip()[:200]

    try:
        sender = db.session.get(User, sender_id)
        if sender is None:
            raise TransferError("Sender account not found.")

        recipient = User.query.filter_by(username=clean_recipient).first()
        if recipient is None:
            raise RecipientNotFoundError(f"Recipient '{clean_recipient}' was not found.")

        if recipient.id == sender.id:
            raise SelfTransferError("You cannot transfer funds to your own account.")

        # Atomic debit: only succeeds if sender still has sufficient balance.
        debit_result = db.session.execute(
            update(User)
            .where(User.id == sender.id, User.balance_cents >= amount_cents)
            .values(balance_cents=User.balance_cents - amount_cents)
        )
        if debit_result.rowcount != 1:
            raise InsufficientFundsError("Insufficient funds for this transfer.")

        # Atomic credit to recipient.
        credit_result = db.session.execute(
            update(User)
            .where(User.id == recipient.id)
            .values(balance_cents=User.balance_cents + amount_cents)
        )
        if credit_result.rowcount != 1:
            raise RecipientNotFoundError(f"Recipient '{clean_recipient}' was not found.")

        transaction = Transaction(
            sender_id=sender.id,
            recipient_id=recipient.id,
            amount_cents=amount_cents,
            description=clean_description,
        )
        db.session.add(transaction)
        db.session.commit()

        # Refresh ORM instances so callers see updated balances immediately.
        db.session.expire(sender)
        db.session.expire(recipient)
        return transaction

    except TransferError:
        db.session.rollback()
        raise
    except Exception:
        db.session.rollback()
        raise
