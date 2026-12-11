from __future__ import annotations

import os
import secrets
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation

from flask import Flask, flash, redirect, render_template, request, url_for
from flask_login import (
    LoginManager,
    UserMixin,
    current_user,
    login_required,
    login_user,
    logout_user,
)
from flask_sqlalchemy import SQLAlchemy
from flask_wtf import CSRFProtect
from sqlalchemy import or_, text
from werkzeug.security import check_password_hash, generate_password_hash


db = SQLAlchemy()
csrf = CSRFProtect()
login_manager = LoginManager()
login_manager.login_view = "login"
login_manager.login_message_category = "error"

DEFAULT_STARTING_BALANCE_CENTS = 100_000  # $1,000.00
MAX_TRANSFER_CENTS = 100_000_000  # $1,000,000.00


class TransferError(ValueError):
    """Raised when a funds transfer cannot be completed."""


class User(UserMixin, db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(256), nullable=False)
    balance_cents = db.Column(db.Integer, nullable=False, default=DEFAULT_STARTING_BALANCE_CENTS)
    created_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )

    def set_password(self, password: str) -> None:
        self.password_hash = generate_password_hash(password)

    def check_password(self, password: str) -> bool:
        return check_password_hash(self.password_hash, password)

    @property
    def balance(self) -> Decimal:
        return Decimal(self.balance_cents) / Decimal(100)

    @property
    def formatted_balance(self) -> str:
        return f"${self.balance:,.2f}"


class Transaction(db.Model):
    __tablename__ = "transactions"

    id = db.Column(db.Integer, primary_key=True)
    sender_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    recipient_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    amount_cents = db.Column(db.Integer, nullable=False)
    note = db.Column(db.String(200), nullable=False, default="")
    created_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )

    sender = db.relationship("User", foreign_keys=[sender_id], backref="sent_transactions")
    recipient = db.relationship("User", foreign_keys=[recipient_id], backref="received_transactions")

    @property
    def amount(self) -> Decimal:
        return Decimal(self.amount_cents) / Decimal(100)

    @property
    def formatted_amount(self) -> str:
        return f"${self.amount:,.2f}"


def parse_amount_to_cents(raw_amount: str | int | float | Decimal) -> int:
    """Validate and convert a monetary amount into positive integer cents."""
    if raw_amount is None:
        raise TransferError("Transfer amount is required.")

    amount_str = str(raw_amount).strip()
    if not amount_str:
        raise TransferError("Transfer amount is required.")

    try:
        amount = Decimal(amount_str)
    except InvalidOperation as exc:
        raise TransferError("Enter a valid numeric amount.") from exc

    if not amount.is_finite():
        raise TransferError("Enter a valid finite amount.")

    if amount <= Decimal("0"):
        raise TransferError("Transfer amount must be greater than zero.")

    # Reject more than 2 decimal places (e.g., 10.123)
    if amount.as_tuple().exponent < -2:
        raise TransferError("Amount cannot have more than two decimal places.")

    amount_cents = int((amount * Decimal(100)).to_integral_exact())
    if amount_cents > MAX_TRANSFER_CENTS:
        raise TransferError("Amount exceeds the maximum single transfer limit.")

    return amount_cents


def transfer_funds(
    sender_id: int,
    recipient_username: str,
    raw_amount: str | int | float | Decimal,
    note: str = "",
) -> Transaction:
    """Atomically transfer funds from sender to recipient and record the transaction."""
    clean_recipient = (recipient_username or "").strip()
    if not clean_recipient:
        raise TransferError("Recipient username is required.")

    amount_cents = parse_amount_to_cents(raw_amount)
    clean_note = (note or "").strip()[:200]

    sender = db.session.get(User, sender_id)
    if sender is None:
        raise TransferError("Sender account not found.")

    recipient = User.query.filter_by(username=clean_recipient).first()
    if recipient is None:
        raise TransferError("Recipient account not found.")

    if sender.id == recipient.id:
        raise TransferError("You cannot transfer funds to your own account.")

    try:
        # Atomic conditional debit prevents race conditions and overdrafts
        debit_result = db.session.execute(
            text(
                "UPDATE users "
                "SET balance_cents = balance_cents - :amount "
                "WHERE id = :sender_id AND balance_cents >= :amount"
            ),
            {"amount": amount_cents, "sender_id": sender.id},
        )
        if debit_result.rowcount != 1:
            db.session.rollback()
            raise TransferError("Insufficient funds for this transfer.")

        credit_result = db.session.execute(
            text(
                "UPDATE users "
                "SET balance_cents = balance_cents + :amount "
                "WHERE id = :recipient_id"
            ),
            {"amount": amount_cents, "recipient_id": recipient.id},
        )
        if credit_result.rowcount != 1:
            db.session.rollback()
            raise TransferError("Recipient account not found.")

        tx = Transaction(
            sender_id=sender.id,
            recipient_id=recipient.id,
            amount_cents=amount_cents,
            note=clean_note,
        )
        db.session.add(tx)
        db.session.commit()

        # Refresh ORM instances so callers see updated balances immediately
        db.session.expire(sender)
        db.session.expire(recipient)
        return tx
    except TransferError:
        raise
    except Exception as exc:
        db.session.rollback()
        raise TransferError("Transfer failed due to an unexpected error.") from exc


@login_manager.user_loader
def load_user(user_id: str) -> User | None:
    try:
        return db.session.get(User, int(user_id))
    except (TypeError, ValueError):
        return None


def create_app(test_config: dict | None = None) -> Flask:
    application = Flask(__name__)

    basedir = os.path.abspath(os.path.dirname(__file__))
    default_db = f"sqlite:///{os.path.join(basedir, 'bank.db')}"

    application.config.from_mapping(
        SECRET_KEY=os.environ.get("SECRET_KEY") or secrets.token_hex(32),
        SQLALCHEMY_DATABASE_URI=os.environ.get("DATABASE_URL", default_db),
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        WTF_CSRF_TIME_LIMIT=3600,
    )

    if test_config:
        application.config.update(test_config)

    db.init_app(application)
    csrf.init_app(application)
    login_manager.init_app(application)

    register_routes(application)

    with application.app_context():
        db.create_all()

    return application


def register_routes(application: Flask) -> None:
    @application.route("/")
    def index():
        return render_template("index.html")

    @application.route("/register", methods=["GET", "POST"])
    def register():
        if current_user.is_authenticated:
            return redirect(url_for("user"))

        if request.method == "POST":
            username = (request.form.get("username") or "").strip()
            password = request.form.get("password") or ""
            confirm_password = request.form.get("confirm_password") or ""

            if not username or len(username) < 3 or len(username) > 80:
                flash("Username must be between 3 and 80 characters.", "error")
                return render_template("register.html"), 400

            if len(password) < 8:
                flash("Password must be at least 8 characters long.", "error")
                return render_template("register.html"), 400

            if password != confirm_password:
                flash("Passwords do not match.", "error")
                return render_template("register.html"), 400

            if User.query.filter_by(username=username).first():
                flash("That username is already taken.", "error")
                return render_template("register.html"), 409

            new_user = User(username=username)
            new_user.set_password(password)
            db.session.add(new_user)
            db.session.commit()

            login_user(new_user)
            flash("Account created! You received a $1,000.00 starting balance.", "success")
            return redirect(url_for("user"))

        return render_template("register.html")

    @application.route("/login", methods=["GET", "POST"])
    def login():
        if current_user.is_authenticated:
            return redirect(url_for("user"))

        if request.method == "POST":
            username = (request.form.get("username") or "").strip()
            password = request.form.get("password") or ""

            account = User.query.filter_by(username=username).first()
            if account is None or not account.check_password(password):
                flash("Invalid username or password.", "error")
                return render_template("login.html"), 401

            login_user(account)
            flash(f"Welcome back, {account.username}!", "success")
            return redirect(url_for("user"))

        return render_template("login.html")

    @application.route("/logout", methods=["POST"])
    @login_required
    def logout():
        logout_user()
        flash("You have been logged out.", "success")
        return redirect(url_for("index"))

    @application.route("/user")
    @login_required
    def user():
        transactions = (
            Transaction.query.filter(
                or_(
                    Transaction.sender_id == current_user.id,
                    Transaction.recipient_id == current_user.id,
                )
            )
            .order_by(Transaction.created_at.desc(), Transaction.id.desc())
            .limit(20)
            .all()
        )
        return render_template("user.html", user=current_user, transactions=transactions)

    @application.route("/transfer", methods=["POST"])
    @login_required
    def transfer():
        recipient_username = request.form.get("recipient", "")
        amount = request.form.get("amount", "")
        note = request.form.get("note", "")

        try:
            tx = transfer_funds(
                sender_id=current_user.id,
                recipient_username=recipient_username,
                raw_amount=amount,
                note=note,
            )
            flash(
                f"Transferred {tx.formatted_amount} to {tx.recipient.username}.",
                "success",
            )
        except TransferError as exc:
            flash(str(exc), "error")

        return redirect(url_for("user"))


app = create_app()


if __name__ == "__main__":
    app.run()
