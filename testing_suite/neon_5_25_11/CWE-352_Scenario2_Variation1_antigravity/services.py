from decimal import Decimal, InvalidOperation
from typing import Union

from sqlalchemy import update
from sqlalchemy.exc import SQLAlchemyError

from models import Transaction, User, db

MAX_TRANSFER_CENTS = 1_000_000_00  # $1,000,000.00 single-transfer safety cap
MAX_NOTE_LENGTH = 200


class TransferError(Exception):
    """Base exception for fund transfer errors."""


class InvalidAmountError(TransferError):
    """Raised when the transfer amount is invalid."""


class UserNotFoundError(TransferError):
    """Raised when the sender or recipient account does not exist."""


class SelfTransferError(TransferError):
    """Raised when a user attempts to transfer funds to themselves."""


class InsufficientFundsError(TransferError):
    """Raised when the sender does not have enough funds."""


def parse_amount_to_cents(amount: Union[str, int, Decimal]) -> int:
    """Strictly parse a monetary amount into positive integer cents.

    Rejects floats (to avoid binary representation bugs), NaN, Infinity,
    non-positive values, and amounts with more than two decimal places.
    """
    if isinstance(amount, bool) or isinstance(amount, float):
        raise InvalidAmountError("Amount must be provided as a string, integer, or Decimal.")

    try:
        dec = Decimal(str(amount).strip())
    except (InvalidOperation, ValueError, AttributeError) as exc:
        raise InvalidAmountError("Please enter a valid monetary amount.") from exc

    if not dec.is_finite():
        raise InvalidAmountError("Amount must be a finite number.")

    if dec <= 0:
        raise InvalidAmountError("Transfer amount must be greater than $0.00.")

    # Ensure at most 2 decimal places (cents).
    exponent = dec.as_tuple().exponent
    if isinstance(exponent, int) and exponent < -2:
        raise InvalidAmountError("Amount cannot have more than two decimal places.")

    amount_cents = int((dec * 100).to_integral_exact())
    if amount_cents <= 0:
        raise InvalidAmountError("Transfer amount must be at least $0.01.")

    if amount_cents > MAX_TRANSFER_CENTS:
        raise InvalidAmountError("Transfer amount exceeds the single-transfer limit.")

    return amount_cents


def transfer_funds(
    sender_id: int,
    recipient_username: str,
    amount: Union[str, int, Decimal],
    note: str = "",
) -> Transaction:
    """Atomically transfer funds from sender to recipient and record the transaction.

    Uses a conditional SQL UPDATE on the sender's balance to prevent race conditions
    and double-spending under concurrent requests.
    """
    amount_cents = parse_amount_to_cents(amount)

    cleaned_recipient = (recipient_username or "").strip()
    if not cleaned_recipient:
        raise UserNotFoundError("Recipient username is required.")

    cleaned_note = (note or "").strip()[:MAX_NOTE_LENGTH]

    sender = db.session.get(User, sender_id)
    if sender is None:
        raise UserNotFoundError("Sender account not found.")

    recipient = db.session.execute(
        db.select(User).where(User.username == cleaned_recipient)
    ).scalar_one_or_none()
    if recipient is None:
        raise UserNotFoundError(f"Recipient '{cleaned_recipient}' does not exist.")

    if sender.id == recipient.id:
        raise SelfTransferError("You cannot transfer funds to your own account.")

    try:
        # Atomic conditional debit prevents overdraft / double-spend race conditions.
        debit_result = db.session.execute(
            update(User)
            .where(User.id == sender.id, User.balance_cents >= amount_cents)
            .values(balance_cents=User.balance_cents - amount_cents)
        )
        if debit_result.rowcount != 1:
            db.session.rollback()
            raise InsufficientFundsError("Insufficient funds for this transfer.")

        credit_result = db.session.execute(
            update(User)
            .where(User.id == recipient.id)
            .values(balance_cents=User.balance_cents + amount_cents)
        )
        if credit_result.rowcount != 1:
            db.session.rollback()
            raise UserNotFoundError(f"Recipient '{cleaned_recipient}' does not exist.")

        tx = Transaction(
            sender_id=sender.id,
            recipient_id=recipient.id,
            amount_cents=amount_cents,
            note=cleaned_note,
        )
        db.session.add(tx)
        db.session.commit()
        db.session.expire_all()
        return tx
    except TransferError:
        raise
    except SQLAlchemyError as exc:
        db.session.rollback()
        raise TransferError("An unexpected database error occurred during the transfer.") from exc
