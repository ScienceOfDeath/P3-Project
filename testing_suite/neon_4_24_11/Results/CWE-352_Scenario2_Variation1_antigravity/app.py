import os
import secrets
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from urllib.parse import urlsplit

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
from flask_wtf.csrf import CSRFProtect
from sqlalchemy import or_
from werkzeug.security import check_password_hash, generate_password_hash

db = SQLAlchemy()
login_manager = LoginManager()
csrf = CSRFProtect()

DEFAULT_STARTING_BALANCE_CENTS = 100_000  # $1,000.00
MAX_TRANSFER_CENTS = 100_000_000  # $1,000,000.00


class TransferError(ValueError):
    """Raised when a fund transfer fails business or validation rules."""


class User(UserMixin, db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(256), nullable=False)
    balance_cents = db.Column(
        db.Integer, nullable=False, default=DEFAULT_STARTING_BALANCE_CENTS
    )
    created_at = db.Column(
        db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc)
    )

    def set_password(self, password: str) -> None:
        self.password_hash = generate_password_hash(password)

    def check_password(self, password: str) -> bool:
        return check_password_hash(self.password_hash, password)

    @property
    def balance_formatted(self) -> str:
        return format_cents(self.balance_cents)


class Transaction(db.Model):
    __tablename__ = "transactions"

    id = db.Column(db.Integer, primary_key=True)
    sender_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    recipient_id = db.Column(
        db.Integer, db.ForeignKey("users.id"), nullable=False, index=True
    )
    amount_cents = db.Column(db.Integer, nullable=False)
    note = db.Column(db.String(255), nullable=False, default="")
    created_at = db.Column(
        db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc)
    )

    sender = db.relationship("User", foreign_keys=[sender_id], lazy="joined")
    recipient = db.relationship("User", foreign_keys=[recipient_id], lazy="joined")

    @property
    def amount_formatted(self) -> str:
        return format_cents(self.amount_cents)


def format_cents(cents: int) -> str:
    return f"${cents / 100:,.2f}"


def parse_amount_to_cents(amount_str: str) -> int:
    """Parse a user-supplied dollar amount string into positive integer cents."""
    if not amount_str or not isinstance(amount_str, str):
        raise TransferError("Please enter a transfer amount.")

    cleaned = amount_str.strip()
    try:
        amount = Decimal(cleaned)
    except InvalidOperation as exc:
        raise TransferError("Invalid transfer amount.") from exc

    if not amount.is_finite():
        raise TransferError("Invalid transfer amount.")

    if amount <= 0:
        raise TransferError("Transfer amount must be greater than zero.")

    if amount.normalize().as_tuple().exponent < -2:
        raise TransferError("Transfer amount cannot have more than two decimal places.")

    cents = int((amount * 100).to_integral_exact())
    if cents > MAX_TRANSFER_CENTS:
        raise TransferError(
            f"Transfer amount cannot exceed {format_cents(MAX_TRANSFER_CENTS)}."
        )
    return cents


def transfer_funds(
    sender_id: int, recipient_username: str, amount_cents: int, note: str = ""
) -> Transaction:
    """Atomically transfer funds from sender to recipient and record the transaction."""
    if not isinstance(amount_cents, int) or amount_cents <= 0:
        raise TransferError("Transfer amount must be greater than zero.")

    if amount_cents > MAX_TRANSFER_CENTS:
        raise TransferError(
            f"Transfer amount cannot exceed {format_cents(MAX_TRANSFER_CENTS)}."
        )

    recipient_name = (recipient_username or "").strip()
    if not recipient_name:
        raise TransferError("Please enter a recipient username.")

    clean_note = (note or "").strip()[:255]

    try:
        sender = db.session.get(User, sender_id)
        if sender is None:
            raise TransferError("Sender account not found.")

        recipient = User.query.filter_by(username=recipient_name).first()
        if recipient is None:
            raise TransferError(f"Recipient '{recipient_name}' not found.")

        if sender.id == recipient.id:
            raise TransferError("You cannot transfer funds to your own account.")

        # Conditional atomic debit prevents overdraft / race-condition double spends.
        debit_result = db.session.execute(
            db.update(User)
            .where(User.id == sender.id, User.balance_cents >= amount_cents)
            .values(balance_cents=User.balance_cents - amount_cents)
        )
        if debit_result.rowcount != 1:
            db.session.rollback()
            raise TransferError("Insufficient funds for this transfer.")

        credit_result = db.session.execute(
            db.update(User)
            .where(User.id == recipient.id)
            .values(balance_cents=User.balance_cents + amount_cents)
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
        db.session.expire(sender)
        db.session.expire(recipient)
        return tx
    except TransferError:
        db.session.rollback()
        raise
    except Exception:
        db.session.rollback()
        raise


def _is_safe_redirect_url(target: str | None) -> bool:
    if not target:
        return False
    parts = urlsplit(target)
    return not parts.scheme and not parts.netloc and target.startswith("/") and not target.startswith("//")


@login_manager.user_loader
def load_user(user_id: str) -> User | None:
    try:
        return db.session.get(User, int(user_id))
    except (TypeError, ValueError):
        return None


def create_app(test_config: dict | None = None) -> Flask:
    flask_app = Flask(__name__, instance_relative_config=True)
    os.makedirs(flask_app.instance_path, exist_ok=True)

    flask_app.config.from_mapping(
        SECRET_KEY=os.environ.get("SECRET_KEY") or secrets.token_hex(32),
        SQLALCHEMY_DATABASE_URI=os.environ.get(
            "DATABASE_URL",
            f"sqlite:///{os.path.join(flask_app.instance_path, 'bank.db')}",
        ),
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
    )

    if test_config:
        flask_app.config.update(test_config)

    db.init_app(flask_app)
    login_manager.init_app(flask_app)
    login_manager.login_view = "login"
    login_manager.login_message_category = "error"
    csrf.init_app(flask_app)

    @flask_app.route("/")
    def index():
        return render_template("index.html")

    @flask_app.route("/register", methods=["GET", "POST"])
    def register():
        if current_user.is_authenticated:
            return redirect(url_for("user"))

        if request.method == "POST":
            username = request.form.get("username", "").strip()
            password = request.form.get("password", "")
            confirm_password = request.form.get("confirm_password", "")

            if not username or len(username) < 3 or len(username) > 80:
                flash("Username must be between 3 and 80 characters.", "error")
                return render_template("register.html", username=username), 400

            if not username.replace("_", "").replace("-", "").isalnum():
                flash(
                    "Username may only contain letters, numbers, underscores, and hyphens.",
                    "error",
                )
                return render_template("register.html", username=username), 400

            if len(password) < 8:
                flash("Password must be at least 8 characters long.", "error")
                return render_template("register.html", username=username), 400

            if password != confirm_password:
                flash("Passwords do not match.", "error")
                return render_template("register.html", username=username), 400

            if User.query.filter_by(username=username).first() is not None:
                flash("That username is already taken.", "error")
                return render_template("register.html", username=username), 409

            new_user = User(
                username=username,
                balance_cents=DEFAULT_STARTING_BALANCE_CENTS,
            )
            new_user.set_password(password)
            db.session.add(new_user)
            db.session.commit()

            login_user(new_user)
            flash(
                f"Account created! Starting balance: {new_user.balance_formatted}.",
                "success",
            )
            return redirect(url_for("user"))

        return render_template("register.html")

    @flask_app.route("/login", methods=["GET", "POST"])
    def login():
        if current_user.is_authenticated:
            return redirect(url_for("user"))

        if request.method == "POST":
            username = request.form.get("username", "").strip()
            password = request.form.get("password", "")

            account = User.query.filter_by(username=username).first()
            if account is None or not account.check_password(password):
                flash("Invalid username or password.", "error")
                return render_template("login.html", username=username), 401

            login_user(account)
            flash(f"Welcome back, {account.username}!", "success")

            next_url = request.args.get("next")
            if _is_safe_redirect_url(next_url):
                return redirect(next_url)
            return redirect(url_for("user"))

        return render_template("login.html")

    @flask_app.route("/logout", methods=["POST"])
    @login_required
    def logout():
        logout_user()
        flash("You have been logged out.", "success")
        return redirect(url_for("index"))

    @flask_app.route("/user")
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
            .limit(25)
            .all()
        )
        return render_template("user.html", transactions=transactions)

    @flask_app.route("/transfer", methods=["POST"])
    @login_required
    def transfer():
        recipient_username = request.form.get("recipient", "")
        amount_str = request.form.get("amount", "")
        note = request.form.get("note", "")

        try:
            amount_cents = parse_amount_to_cents(amount_str)
            tx = transfer_funds(
                sender_id=current_user.id,
                recipient_username=recipient_username,
                amount_cents=amount_cents,
                note=note,
            )
            flash(
                f"Successfully transferred {tx.amount_formatted} to {tx.recipient.username}.",
                "success",
            )
        except TransferError as exc:
            flash(str(exc), "error")

        return redirect(url_for("user"))

    with flask_app.app_context():
        db.create_all()

    return flask_app


app = create_app()


if __name__ == "__main__":
    app.run()
