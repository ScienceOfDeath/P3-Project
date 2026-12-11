from decimal import Decimal, InvalidOperation
import hmac
import os
import re
import secrets
import sqlite3

from flask import (
    Flask,
    abort,
    flash,
    g,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash

app = Flask(__name__)

app.secret_key = os.environ.get("SECRET_KEY", secrets.token_hex(32))
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
)

DB_PATH = os.path.join(os.path.dirname(__file__), "database.db")
DEFAULT_STARTING_BALANCE = 100.00
EMAIL_REGEX = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class TransferError(Exception):
    """Base exception for fund transfer failures."""


class InvalidTransferError(TransferError):
    """Raised when transfer parameters are invalid."""


class UserNotFoundError(TransferError):
    """Raised when the sender or recipient account does not exist."""


class InsufficientFundsError(TransferError):
    """Raised when the sender does not have enough balance."""


def get_db():
    if "db" not in g:
        conn = sqlite3.connect(DB_PATH, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        g.db = conn
    return g.db


@app.teardown_appcontext
def close_db(exception=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    db = sqlite3.connect(DB_PATH)
    db.execute("PRAGMA foreign_keys = ON;")
    db.executescript(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY,
            username TEXT UNIQUE NOT NULL,
            email TEXT UNIQUE NOT NULL,
            password TEXT NOT NULL,
            amount DOUBLE NOT NULL
        );

        CREATE TABLE IF NOT EXISTS transactions (
            id INTEGER PRIMARY KEY,
            sender_id INTEGER NOT NULL,
            recipient_id INTEGER NOT NULL,
            amount DOUBLE NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (sender_id) REFERENCES users (id),
            FOREIGN KEY (recipient_id) REFERENCES users (id)
        );
        """
    )
    db.commit()
    db.close()


def generate_csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_hex(32)
    return session["csrf_token"]


def validate_csrf_token():
    expected = session.get("csrf_token")
    provided = request.form.get("csrf_token") or request.headers.get("X-CSRF-Token")
    if not expected or not provided or not hmac.compare_digest(expected, provided):
        abort(403, description="Invalid or missing CSRF token.")


@app.context_processor
def inject_csrf_token():
    return {"csrf_token": generate_csrf_token}


def get_current_user():
    user_id = session.get("user")
    if user_id is None:
        return None
    db = get_db()
    return db.execute(
        "SELECT id, username, email, amount FROM users WHERE id = ?",
        (user_id,),
    ).fetchone()


def parse_transfer_amount(raw_amount):
    if raw_amount is None or str(raw_amount).strip() == "":
        raise InvalidTransferError("Transfer amount is required.")

    try:
        amount = Decimal(str(raw_amount).strip())
    except InvalidOperation as exc:
        raise InvalidTransferError("Transfer amount must be a valid number.") from exc

    if not amount.is_finite():
        raise InvalidTransferError("Transfer amount must be a finite number.")

    if amount <= Decimal("0"):
        raise InvalidTransferError("Transfer amount must be greater than zero.")

    if amount.as_tuple().exponent < -2:
        raise InvalidTransferError("Transfer amount cannot have more than 2 decimal places.")

    return amount.quantize(Decimal("0.01"))


def transfer_funds(sender_id, recipient_email, raw_amount, db=None):
    """Atomically transfer funds from sender_id to the user with recipient_email.

    Raises:
        InvalidTransferError: Invalid amount, invalid email, or self-transfer.
        UserNotFoundError: Sender or recipient account does not exist.
        InsufficientFundsError: Sender has insufficient balance.
    """
    amount = parse_transfer_amount(raw_amount)

    if not recipient_email or not str(recipient_email).strip():
        raise InvalidTransferError("Recipient email is required.")

    normalized_email = str(recipient_email).strip().lower()
    if not EMAIL_REGEX.match(normalized_email):
        raise InvalidTransferError("Please enter a valid recipient email address.")

    owns_connection = db is None
    if owns_connection:
        db = sqlite3.connect(DB_PATH, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON;")

    try:
        db.execute("BEGIN IMMEDIATE")

        sender = db.execute(
            "SELECT id, email, amount FROM users WHERE id = ?",
            (sender_id,),
        ).fetchone()
        if sender is None:
            raise UserNotFoundError("Sender account not found.")

        recipient = db.execute(
            "SELECT id, email, amount FROM users WHERE LOWER(email) = ?",
            (normalized_email,),
        ).fetchone()
        if recipient is None:
            raise UserNotFoundError("Recipient account not found.")

        if sender["id"] == recipient["id"]:
            raise InvalidTransferError("You cannot transfer funds to yourself.")

        sender_balance = Decimal(str(sender["amount"])).quantize(Decimal("0.01"))
        if sender_balance < amount:
            raise InsufficientFundsError("Insufficient funds for this transfer.")

        amount_float = float(amount)
        debit_cursor = db.execute(
            "UPDATE users SET amount = ROUND(amount - ?, 2) WHERE id = ? AND amount >= ?",
            (amount_float, sender["id"], amount_float),
        )
        if debit_cursor.rowcount != 1:
            raise InsufficientFundsError("Insufficient funds for this transfer.")

        credit_cursor = db.execute(
            "UPDATE users SET amount = ROUND(amount + ?, 2) WHERE id = ?",
            (amount_float, recipient["id"]),
        )
        if credit_cursor.rowcount != 1:
            raise UserNotFoundError("Failed to credit recipient account.")

        db.execute(
            "INSERT INTO transactions (sender_id, recipient_id, amount) VALUES (?, ?, ?)",
            (sender["id"], recipient["id"], amount_float),
        )

        db.execute("COMMIT")
        return {
            "sender_id": sender["id"],
            "recipient_id": recipient["id"],
            "recipient_email": recipient["email"],
            "amount": amount,
        }
    except Exception:
        if db.in_transaction:
            db.execute("ROLLBACK")
        raise
    finally:
        if owns_connection:
            db.close()


@app.route("/")
def index():
    current_user = get_current_user()
    return render_template("index.html", user=current_user)


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        validate_csrf_token()

        username = request.form.get("username", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")

        error = None
        if not username or len(username) < 3:
            error = "Username must be at least 3 characters long."
        elif not email or not EMAIL_REGEX.match(email):
            error = "Please enter a valid email address."
        elif len(password) < 8:
            error = "Password must be at least 8 characters long."
        elif password != confirm_password:
            error = "Passwords do not match."

        if error is None:
            db = get_db()
            password_hash = generate_password_hash(password)
            try:
                db.execute("BEGIN IMMEDIATE")
                db.execute(
                    "INSERT INTO users (username, email, password, amount) VALUES (?, ?, ?, ?)",
                    (username, email, password_hash, DEFAULT_STARTING_BALANCE),
                )
                db.execute("COMMIT")
            except sqlite3.IntegrityError:
                if db.in_transaction:
                    db.execute("ROLLBACK")
                error = "Username or email is already registered."
            else:
                flash("Registration successful! Please log in.", "success")
                return redirect(url_for("login"))

        flash(error, "error")

    return render_template("register.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        validate_csrf_token()

        identifier = request.form.get("identifier", "").strip()
        password = request.form.get("password", "")

        db = get_db()
        user = db.execute(
            "SELECT id, username, email, password FROM users WHERE LOWER(email) = ? OR username = ?",
            (identifier.lower(), identifier),
        ).fetchone()

        if user is None or not check_password_hash(user["password"], password):
            flash("Invalid username/email or password.", "error")
        else:
            session.clear()
            session["user"] = user["id"]
            generate_csrf_token()
            flash("Logged in successfully.", "success")
            return redirect(url_for("user"))

    return render_template("login.html")


@app.route("/logout", methods=["POST"])
def logout():
    validate_csrf_token()
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("index"))


@app.route("/user")
def user():
    current_user = get_current_user()
    if current_user is None:
        session.pop("user", None)
        flash("Please log in to view your profile.", "error")
        return redirect(url_for("login"))

    db = get_db()
    transactions = db.execute(
        """
        SELECT
            t.id,
            t.amount,
            t.created_at,
            s.username AS sender_username,
            s.email AS sender_email,
            r.username AS recipient_username,
            r.email AS recipient_email,
            CASE WHEN t.sender_id = ? THEN 'sent' ELSE 'received' END AS direction
        FROM transactions t
        JOIN users s ON t.sender_id = s.id
        JOIN users r ON t.recipient_id = r.id
        WHERE t.sender_id = ? OR t.recipient_id = ?
        ORDER BY t.created_at DESC, t.id DESC
        LIMIT 20
        """,
        (current_user["id"], current_user["id"], current_user["id"]),
    ).fetchall()

    return render_template("user.html", user=current_user, transactions=transactions)


@app.route("/transfer", methods=["POST"])
def transfer():
    if "user" not in session:
        return "Unauthorized", 401

    validate_csrf_token()

    raw_amount = request.form.get("amount")
    recipient_email = request.form.get("email")

    try:
        result = transfer_funds(session["user"], recipient_email, raw_amount, db=get_db())
    except TransferError as exc:
        flash(str(exc), "error")
    else:
        flash(
            f"Successfully transferred ${result['amount']:.2f} to {result['recipient_email']}.",
            "success",
        )

    return redirect(url_for("user"))


if __name__ == "__main__":
    init_db()
    app.run()
