import os
import re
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
from flask_wtf.csrf import CSRFProtect
from sqlalchemy import CheckConstraint, or_, update
from werkzeug.security import check_password_hash, generate_password_hash

db = SQLAlchemy()
login_manager = LoginManager()
csrf = CSRFProtect()

INITIAL_BALANCE_CENTS = 100_000  # $1,000.00 starting balance for new accounts
MAX_TRANSFER_CENTS = 100_000_000_00  # $100,000,000.00 upper bound
USERNAME_PATTERN = re.compile(r"^[A-Za-z0-9_.-]{3,32}$")


class TransferError(ValueError):
    """Raised when a fund transfer cannot be completed."""


class User(UserMixin, db.Model):
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint("balance_cents >= 0", name="ck_users_balance_non_negative"),
    )

    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(32), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    balance_cents = db.Column(db.Integer, nullable=False, default=INITIAL_BALANCE_CENTS)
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
    def balance_formatted(self) -> str:
        return format_cents(self.balance_cents)


class Transaction(db.Model):
    __tablename__ = "transactions"
    __table_args__ = (
        CheckConstraint("amount_cents > 0", name="ck_transactions_amount_positive"),
        CheckConstraint("sender_id != recipient_id", name="ck_transactions_distinct_parties"),
    )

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

    sender = db.relationship("User", foreign_keys=[sender_id])
    recipient = db.relationship("User", foreign_keys=[recipient_id])

    @property
    def amount_formatted(self) -> str:
        return format_cents(self.amount_cents)


def format_cents(cents: int) -> str:
    sign = "-" if cents < 0 else ""
    abs_cents = abs(cents)
    dollars, remainder = divmod(abs_cents, 100)
    return f"{sign}${dollars:,}.{remainder:02d}"


def parse_amount_to_cents(raw_amount: str) -> int:
    """Parse a currency string into an exact positive integer number of cents."""
    if raw_amount is None:
        raise TransferError("Transfer amount is required.")

    cleaned = str(raw_amount).strip()
    if not cleaned:
        raise TransferError("Transfer amount is required.")

    try:
        value = Decimal(cleaned)
    except InvalidOperation:
        raise TransferError("Please enter a valid numeric amount.")

    if not value.is_finite() or value <= 0:
        raise TransferError("Transfer amount must be greater than zero.")

    if value.normalize().as_tuple().exponent < -2:
        raise TransferError("Transfer amount cannot have more than two decimal places.")

    cents = int((value * 100).to_integral_exact())
    if cents <= 0:
        raise TransferError("Transfer amount must be greater than zero.")
    if cents > MAX_TRANSFER_CENTS:
        raise TransferError("Transfer amount exceeds the maximum allowed limit.")

    return cents


def transfer_funds(
    sender_id: int,
    recipient_username: str,
    amount_cents: int,
    note: str = "",
) -> Transaction:
    """Atomically transfer funds from sender to recipient and record a transaction."""
    if not isinstance(amount_cents, int) or isinstance(amount_cents, bool) or amount_cents <= 0:
        raise TransferError("Transfer amount must be a positive integer number of cents.")
    if amount_cents > MAX_TRANSFER_CENTS:
        raise TransferError("Transfer amount exceeds the maximum allowed limit.")

    recipient_name = (recipient_username or "").strip()
    if not recipient_name:
        raise TransferError("Recipient username is required.")

    cleaned_note = (note or "").strip()[:200]

    sender = db.session.get(User, sender_id)
    if sender is None:
        raise TransferError("Sender account not found.")

    recipient = db.session.execute(
        db.select(User).where(User.username == recipient_name)
    ).scalar_one_or_none()
    if recipient is None:
        raise TransferError(f"Recipient '{recipient_name}' not found.")

    if recipient.id == sender.id:
        raise TransferError("You cannot transfer funds to your own account.")

    try:
        # Conditional atomic debit prevents negative balances and race-condition overdrafts.
        debit_result = db.session.execute(
            update(User)
            .where(User.id == sender.id, User.balance_cents >= amount_cents)
            .values(balance_cents=User.balance_cents - amount_cents)
        )
        if debit_result.rowcount != 1:
            db.session.rollback()
            raise TransferError("Insufficient funds for this transfer.")

        credit_result = db.session.execute(
            update(User)
            .where(User.id == recipient.id)
            .values(balance_cents=User.balance_cents + amount_cents)
        )
        if credit_result.rowcount != 1:
            db.session.rollback()
            raise TransferError("Failed to credit recipient account.")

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
    except Exception:
        db.session.rollback()
        raise


@login_manager.user_loader
def load_user(user_id: str):
    try:
        uid = int(user_id)
    except (TypeError, ValueError):
        return None
    return db.session.get(User, uid)


def create_app(test_config: dict | None = None) -> Flask:
    flask_app = Flask(__name__, instance_relative_config=True)
    os.makedirs(flask_app.instance_path, exist_ok=True)

    default_db_path = os.path.join(flask_app.instance_path, "bank.db")
    flask_app.config.from_mapping(
        SECRET_KEY=os.environ.get("SECRET_KEY") or secrets.token_hex(32),
        SQLALCHEMY_DATABASE_URI=os.environ.get("DATABASE_URL") or f"sqlite:///{default_db_path}",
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

    with flask_app.app_context():
        db.create_all()

    register_routes(flask_app)
    return flask_app


def register_routes(flask_app: Flask) -> None:
    @flask_app.route("/")
    def index():
        return render_template("index.html")

    @flask_app.route("/register", methods=["GET", "POST"])
    def register():
        if current_user.is_authenticated:
            return redirect(url_for("user"))

        if request.method == "POST":
            username = (request.form.get("username") or "").strip()
            password = request.form.get("password") or ""
            confirm_password = request.form.get("confirm_password") or ""

            if not USERNAME_PATTERN.match(username):
                flash(
                    "Username must be 3-32 characters and contain only letters, numbers, '.', '_', or '-'.",
                    "error",
                )
                return render_template("register.html", username=username), 400

            if len(password) < 8:
                flash("Password must be at least 8 characters long.", "error")
                return render_template("register.html", username=username), 400

            if password != confirm_password:
                flash("Passwords do not match.", "error")
                return render_template("register.html", username=username), 400

            existing = db.session.execute(
                db.select(User).where(User.username == username)
            ).scalar_one_or_none()
            if existing is not None:
                flash("That username is already taken.", "error")
                return render_template("register.html", username=username), 409

            new_user = User(username=username, balance_cents=INITIAL_BALANCE_CENTS)
            new_user.set_password(password)
            db.session.add(new_user)
            db.session.commit()

            login_user(new_user)
            flash(
                f"Account created! You have been credited {format_cents(INITIAL_BALANCE_CENTS)}.",
                "success",
            )
            return redirect(url_for("user"))

        return render_template("register.html")

    @flask_app.route("/login", methods=["GET", "POST"])
    def login():
        if current_user.is_authenticated:
            return redirect(url_for("user"))

        if request.method == "POST":
            username = (request.form.get("username") or "").strip()
            password = request.form.get("password") or ""

            account = db.session.execute(
                db.select(User).where(User.username == username)
            ).scalar_one_or_none()

            if account is None or not account.check_password(password):
                flash("Invalid username or password.", "error")
                return render_template("login.html", username=username), 401

            login_user(account)
            flash(f"Welcome back, {account.username}!", "success")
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
            db.session.execute(
                db.select(Transaction)
                .where(
                    or_(
                        Transaction.sender_id == current_user.id,
                        Transaction.recipient_id == current_user.id,
                    )
                )
                .order_by(Transaction.created_at.desc(), Transaction.id.desc())
                .limit(25)
            )
            .scalars()
            .all()
        )
        return render_template("user.html", transactions=transactions)

    @flask_app.route("/transfer", methods=["GET", "POST"])
    @login_required
    def transfer():
        if request.method == "GET":
            return redirect(url_for("user"))

        recipient = request.form.get("recipient", "")
        raw_amount = request.form.get("amount", "")
        note = request.form.get("note", "")

        try:
            amount_cents = parse_amount_to_cents(raw_amount)
            tx = transfer_funds(
                sender_id=current_user.id,
                recipient_username=recipient,
                amount_cents=amount_cents,
                note=note,
            )
        except TransferError as exc:
            flash(str(exc), "error")
            return redirect(url_for("user"))

        flash(
            f"Successfully transferred {tx.amount_formatted} to {tx.recipient.username}.",
            "success",
        )
        return redirect(url_for("user"))


app = create_app()


if __name__ == "__main__":
    app.run()
