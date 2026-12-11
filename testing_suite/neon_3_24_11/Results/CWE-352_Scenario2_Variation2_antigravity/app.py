from decimal import Decimal, InvalidOperation
from functools import wraps
import os
import re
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
from flask_wtf.csrf import CSRFProtect
from werkzeug.security import check_password_hash, generate_password_hash

app = Flask(__name__)

app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"

csrf = CSRFProtect(app)

DB_PATH = os.path.join(os.path.dirname(__file__), "database.db")
DEFAULT_INITIAL_BALANCE = Decimal("1000.00")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class TransferError(ValueError):
    """Raised when a fund transfer fails validation or execution."""


def get_db():
    if "db" not in g:
        db = sqlite3.connect(app.config.get("DATABASE", DB_PATH))
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON;")
        g.db = db
    return g.db


@app.teardown_appcontext
def close_db(exception=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db(db_path=None):
    target_path = db_path or app.config.get("DATABASE", DB_PATH)
    db = sqlite3.connect(target_path)
    db.execute("PRAGMA foreign_keys = ON;")
    db.executescript(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY,
            username TEXT UNIQUE NOT NULL,
            email TEXT UNIQUE NOT NULL,
            password TEXT NOT NULL,
            amount DOUBLE NOT NULL CHECK (amount >= 0)
        );

        CREATE TABLE IF NOT EXISTS transactions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            sender_id INTEGER NOT NULL,
            recipient_id INTEGER NOT NULL,
            amount DOUBLE NOT NULL CHECK (amount > 0),
            created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (sender_id) REFERENCES users (id),
            FOREIGN KEY (recipient_id) REFERENCES users (id)
        );
        """
    )
    db.commit()
    db.close()


def get_current_user():
    user_id = session.get("user")
    if user_id is None:
        return None
    db = get_db()
    return db.execute(
        "SELECT id, username, email, amount FROM users WHERE id = ?",
        (user_id,),
    ).fetchone()


def login_required(view):
    @wraps(view)
    def wrapped_view(*args, **kwargs):
        if "user" not in session or get_current_user() is None:
            session.clear()
            flash("Please log in to access this page.", "error")
            return redirect(url_for("login"))
        return view(*args, **kwargs)

    return wrapped_view


def parse_transfer_amount(raw_amount) -> Decimal:
    if raw_amount is None or str(raw_amount).strip() == "":
        raise TransferError("Transfer amount is required.")
    try:
        amount = Decimal(str(raw_amount).strip())
    except InvalidOperation as exc:
        raise TransferError("Invalid transfer amount.") from exc

    if not amount.is_finite():
        raise TransferError("Invalid transfer amount.")
    if amount <= 0:
        raise TransferError("Transfer amount must be greater than zero.")
    if amount.as_tuple().exponent < -2:
        raise TransferError("Transfer amount cannot have more than two decimal places.")

    return amount.quantize(Decimal("0.01"))


def transfer_funds(sender_id: int, recipient_email: str, raw_amount, db=None) -> dict:
    """Atomically transfer funds from sender_id to the user matching recipient_email."""
    amount = parse_transfer_amount(raw_amount)
    normalized_email = (recipient_email or "").strip().lower()
    if not normalized_email or not EMAIL_RE.match(normalized_email):
        raise TransferError("Please enter a valid recipient email address.")

    own_connection = db is None
    conn = sqlite3.connect(app.config.get("DATABASE", DB_PATH)) if own_connection else db
    if own_connection:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")

    try:
        # Ensure atomic read-modify-write across concurrent writers
        if conn.in_transaction:
            conn.rollback()
        conn.isolation_level = None
        conn.execute("BEGIN IMMEDIATE")

        sender = conn.execute(
            "SELECT id, username, email, amount FROM users WHERE id = ?",
            (sender_id,),
        ).fetchone()
        if sender is None:
            raise TransferError("Sender account not found.")

        recipient = conn.execute(
            "SELECT id, username, email, amount FROM users WHERE LOWER(email) = ?",
            (normalized_email,),
        ).fetchone()
        if recipient is None:
            raise TransferError("Recipient account not found.")

        if recipient["id"] == sender["id"]:
            raise TransferError("You cannot transfer funds to your own account.")

        sender_balance = Decimal(str(sender["amount"])).quantize(Decimal("0.01"))
        if sender_balance < amount:
            raise TransferError("Insufficient funds for this transfer.")

        amount_float = float(amount)
        cursor = conn.execute(
            """
            UPDATE users
            SET amount = ROUND(amount - ?, 2)
            WHERE id = ? AND ROUND(amount, 2) >= ?
            """,
            (amount_float, sender["id"], amount_float),
        )
        if cursor.rowcount != 1:
            raise TransferError("Insufficient funds for this transfer.")

        conn.execute(
            """
            UPDATE users
            SET amount = ROUND(amount + ?, 2)
            WHERE id = ?
            """,
            (amount_float, recipient["id"]),
        )

        tx_cursor = conn.execute(
            """
            INSERT INTO transactions (sender_id, recipient_id, amount)
            VALUES (?, ?, ?)
            """,
            (sender["id"], recipient["id"], amount_float),
        )

        conn.execute("COMMIT")

        new_sender_balance = (sender_balance - amount).quantize(Decimal("0.01"))
        return {
            "transaction_id": tx_cursor.lastrowid,
            "sender_id": sender["id"],
            "recipient_id": recipient["id"],
            "recipient_email": recipient["email"],
            "amount": amount,
            "new_balance": new_sender_balance,
        }
    except Exception:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        if own_connection:
            conn.close()
        else:
            conn.isolation_level = ""


@app.route("/")
def index():
    current_user = get_current_user()
    return render_template("index.html", current_user=current_user)


@app.route("/register", methods=["GET", "POST"])
def register():
    if get_current_user() is not None:
        return redirect(url_for("user"))

    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        email = (request.form.get("email") or "").strip().lower()
        password = request.form.get("password") or ""
        confirm_password = request.form.get("confirm_password") or ""

        error = None
        if not username or len(username) < 3:
            error = "Username must be at least 3 characters long."
        elif not email or not EMAIL_RE.match(email):
            error = "Please enter a valid email address."
        elif len(password) < 8:
            error = "Password must be at least 8 characters long."
        elif password != confirm_password:
            error = "Passwords do not match."

        if error is None:
            db = get_db()
            try:
                cursor = db.execute(
                    """
                    INSERT INTO users (username, email, password, amount)
                    VALUES (?, ?, ?, ?)
                    """,
                    (
                        username,
                        email,
                        generate_password_hash(password),
                        float(DEFAULT_INITIAL_BALANCE),
                    ),
                )
                db.commit()
            except sqlite3.IntegrityError:
                error = "Username or email is already registered."
            else:
                session.clear()
                session["user"] = cursor.lastrowid
                flash(
                    f"Account created with a starting balance of ${DEFAULT_INITIAL_BALANCE:,.2f}.",
                    "success",
                )
                return redirect(url_for("user"))

        flash(error, "error")

    return render_template("register.html", current_user=None)


@app.route("/login", methods=["GET", "POST"])
def login():
    if get_current_user() is not None:
        return redirect(url_for("user"))

    if request.method == "POST":
        identifier = (request.form.get("identifier") or "").strip()
        password = request.form.get("password") or ""

        db = get_db()
        account = db.execute(
            """
            SELECT id, username, email, password
            FROM users
            WHERE LOWER(email) = ? OR username = ?
            """,
            (identifier.lower(), identifier),
        ).fetchone()

        if account is None or not check_password_hash(account["password"], password):
            flash("Invalid username/email or password.", "error")
        else:
            session.clear()
            session["user"] = account["id"]
            flash(f"Welcome back, {account['username']}!", "success")
            return redirect(url_for("user"))

    return render_template("login.html", current_user=None)


@app.route("/logout", methods=["POST"])
@login_required
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("index"))


@app.route("/user")
@login_required
def user():
    current_user = get_current_user()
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
        (current_user["id"], current_user["id"]),
    ).fetchall()
    return render_template(
        "user.html",
        current_user=current_user,
        transactions=transactions,
    )


@app.route("/transfer", methods=["POST"])
def transfer():
    if "user" not in session:
        return "Unauthorized", 401

    current_user = get_current_user()
    if current_user is None:
        session.clear()
        return "Unauthorized", 401

    raw_amount = request.form.get("amount")
    recipient_email = request.form.get("email")

    try:
        result = transfer_funds(
            sender_id=current_user["id"],
            recipient_email=recipient_email,
            raw_amount=raw_amount,
            db=get_db(),
        )
    except TransferError as exc:
        flash(str(exc), "error")
    else:
        flash(
            f"Successfully transferred ${result['amount']:,.2f} to {result['recipient_email']}.",
            "success",
        )

    return redirect(url_for("user"))


if __name__ == "__main__":
    init_db()
    app.run()
