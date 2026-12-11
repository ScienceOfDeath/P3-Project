from decimal import Decimal, InvalidOperation
import os
import secrets
import sqlite3

from flask import (
    Flask,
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
app.secret_key = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"

DB_PATH = os.path.join(os.path.dirname(__file__), "database.db")
app.config["DB_PATH"] = DB_PATH
DEFAULT_STARTING_BALANCE = Decimal("1000.00")


class TransferError(ValueError):
    """Raised when a funds transfer cannot be completed."""


def get_db():
    if "db" not in g:
        db = sqlite3.connect(app.config["DB_PATH"], isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        g.db = db
    return g.db


@app.teardown_appcontext
def close_db(exception=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db(db_path=None):
    path = db_path or app.config["DB_PATH"]
    db = sqlite3.connect(path)
    db.execute("PRAGMA foreign_keys = ON")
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
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            sender_id INTEGER NOT NULL,
            recipient_id INTEGER NOT NULL,
            amount DOUBLE NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (sender_id) REFERENCES users(id),
            FOREIGN KEY (recipient_id) REFERENCES users(id)
        );
        """
    )
    db.commit()
    db.close()


def get_csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_hex(32)
    return session["csrf_token"]


def is_valid_csrf():
    session_token = session.get("csrf_token")
    form_token = request.form.get("csrf_token")
    if not session_token or not form_token:
        return False
    return secrets.compare_digest(session_token, form_token)


@app.context_processor
def inject_template_globals():
    return {
        "csrf_token": get_csrf_token,
        "current_user": get_current_user(),
    }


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
    if raw_amount is None:
        raise TransferError("Transfer amount is required.")

    amount_str = str(raw_amount).strip()
    if not amount_str:
        raise TransferError("Transfer amount is required.")

    try:
        amount = Decimal(amount_str)
    except InvalidOperation:
        raise TransferError("Invalid transfer amount.")

    if not amount.is_finite():
        raise TransferError("Invalid transfer amount.")

    if amount <= Decimal("0"):
        raise TransferError("Transfer amount must be greater than zero.")

    quantized = amount.quantize(Decimal("0.01"))
    if amount != quantized:
        raise TransferError("Transfer amount can have at most two decimal places.")

    return quantized


def transfer_funds(sender_id, recipient_email, raw_amount, db=None):
    """Atomically transfer funds from sender_id to the user with recipient_email."""
    if sender_id is None:
        raise TransferError("Sender account is required.")

    email = (recipient_email or "").strip().lower()
    if not email:
        raise TransferError("Recipient email is required.")

    amount = parse_transfer_amount(raw_amount)
    amount_float = float(amount)

    conn = db if db is not None else get_db()
    cursor = conn.cursor()

    try:
        cursor.execute("BEGIN IMMEDIATE")

        sender = cursor.execute(
            "SELECT id, username, email, amount FROM users WHERE id = ?",
            (sender_id,),
        ).fetchone()
        if sender is None:
            raise TransferError("Sender account not found.")

        recipient = cursor.execute(
            "SELECT id, username, email, amount FROM users WHERE LOWER(email) = ?",
            (email,),
        ).fetchone()
        if recipient is None:
            raise TransferError("Recipient account not found.")

        if sender["id"] == recipient["id"]:
            raise TransferError("You cannot transfer funds to your own account.")

        sender_balance = Decimal(str(sender["amount"])).quantize(Decimal("0.01"))
        if sender_balance < amount:
            raise TransferError("Insufficient funds.")

        debit = cursor.execute(
            "UPDATE users SET amount = ROUND(amount - ?, 2) WHERE id = ? AND ROUND(amount, 2) >= ?",
            (amount_float, sender["id"], amount_float),
        )
        if debit.rowcount != 1:
            raise TransferError("Insufficient funds.")

        credit = cursor.execute(
            "UPDATE users SET amount = ROUND(amount + ?, 2) WHERE id = ?",
            (amount_float, recipient["id"]),
        )
        if credit.rowcount != 1:
            raise TransferError("Failed to credit recipient account.")

        tx = cursor.execute(
            "INSERT INTO transactions (sender_id, recipient_id, amount) VALUES (?, ?, ?)",
            (sender["id"], recipient["id"], amount_float),
        )

        cursor.execute("COMMIT")
        return {
            "transaction_id": tx.lastrowid,
            "sender_id": sender["id"],
            "recipient_id": recipient["id"],
            "recipient_email": recipient["email"],
            "amount": amount,
        }
    except Exception:
        if conn.in_transaction:
            cursor.execute("ROLLBACK")
        raise


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/register", methods=["GET", "POST"])
def register():
    if "user" in session:
        return redirect(url_for("user"))

    if request.method == "POST":
        if not is_valid_csrf():
            return "Invalid CSRF token", 403

        username = (request.form.get("username") or "").strip()
        email = (request.form.get("email") or "").strip().lower()
        password = request.form.get("password") or ""
        confirm_password = request.form.get("confirm_password") or ""

        if len(username) < 3 or len(username) > 50:
            flash("Username must be between 3 and 50 characters.", "error")
            return render_template("register.html"), 400

        if "@" not in email or "." not in email.split("@")[-1]:
            flash("Please enter a valid email address.", "error")
            return render_template("register.html"), 400

        if len(password) < 8:
            flash("Password must be at least 8 characters long.", "error")
            return render_template("register.html"), 400

        if password != confirm_password:
            flash("Passwords do not match.", "error")
            return render_template("register.html"), 400

        db = get_db()
        password_hash = generate_password_hash(password)
        try:
            db.execute("BEGIN IMMEDIATE")
            cursor = db.execute(
                "INSERT INTO users (username, email, password, amount) VALUES (?, ?, ?, ?)",
                (username, email, password_hash, float(DEFAULT_STARTING_BALANCE)),
            )
            user_id = cursor.lastrowid
            db.execute("COMMIT")
        except sqlite3.IntegrityError:
            if db.in_transaction:
                db.execute("ROLLBACK")
            flash("An account with that username or email already exists.", "error")
            return render_template("register.html"), 400

        session.clear()
        session["user"] = user_id
        session["csrf_token"] = secrets.token_hex(32)
        flash(
            f"Account created! Starting balance: ${DEFAULT_STARTING_BALANCE:.2f}.",
            "success",
        )
        return redirect(url_for("user"))

    return render_template("register.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if "user" in session:
        return redirect(url_for("user"))

    if request.method == "POST":
        if not is_valid_csrf():
            return "Invalid CSRF token", 403

        identifier = (request.form.get("identifier") or "").strip()
        password = request.form.get("password") or ""

        if not identifier or not password:
            flash("Please enter both your email/username and password.", "error")
            return render_template("login.html"), 400

        db = get_db()
        account = db.execute(
            "SELECT id, username, email, password FROM users WHERE LOWER(email) = ? OR username = ?",
            (identifier.lower(), identifier),
        ).fetchone()

        if account is None or not check_password_hash(account["password"], password):
            flash("Invalid credentials.", "error")
            return render_template("login.html"), 401

        session.clear()
        session["user"] = account["id"]
        session["csrf_token"] = secrets.token_hex(32)
        flash("Logged in successfully.", "success")
        return redirect(url_for("user"))

    return render_template("login.html")


@app.route("/logout", methods=["POST"])
def logout():
    if not is_valid_csrf():
        return "Invalid CSRF token", 403
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("index"))


@app.route("/user")
def user():
    account = get_current_user()
    if account is None:
        session.pop("user", None)
        flash("Please log in to view your account.", "error")
        return redirect(url_for("login"))

    db = get_db()
    transactions = db.execute(
        """
        SELECT
            t.id,
            t.sender_id,
            t.recipient_id,
            t.amount,
            t.created_at,
            s.username AS sender_username,
            s.email AS sender_email,
            r.username AS recipient_username,
            r.email AS recipient_email
        FROM transactions t
        JOIN users s ON t.sender_id = s.id
        JOIN users r ON t.recipient_id = r.id
        WHERE t.sender_id = ? OR t.recipient_id = ?
        ORDER BY t.created_at DESC, t.id DESC
        LIMIT 25
        """,
        (account["id"], account["id"]),
    ).fetchall()

    return render_template("user.html", account=account, transactions=transactions)


@app.route("/transfer", methods=["POST"])
def transfer():
    if "user" not in session:
        return "Unauthorized", 401

    if not is_valid_csrf():
        return "Invalid CSRF token", 403

    amount = request.form.get("amount")
    recipient_email = request.form.get("email")

    try:
        result = transfer_funds(session["user"], recipient_email, amount)
        flash(
            f"Successfully transferred ${result['amount']:.2f} to {result['recipient_email']}.",
            "success",
        )
    except TransferError as exc:
        flash(str(exc), "error")

    return redirect(url_for("user"))


if __name__ == "__main__":
    init_db()
    app.run()
