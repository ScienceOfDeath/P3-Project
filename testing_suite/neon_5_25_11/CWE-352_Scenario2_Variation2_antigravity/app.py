from decimal import Decimal, InvalidOperation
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
app.secret_key = os.environ.get("SECRET_KEY", secrets.token_hex(32))
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"

csrf = CSRFProtect(app)

DB_PATH = os.path.join(os.path.dirname(__file__), "database.db")
DEFAULT_STARTING_BALANCE = 1000.00
EMAIL_REGEX = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class TransferError(Exception):
    """Raised when a funds transfer cannot be completed."""


def get_db():
    if "db" not in g:
        conn = sqlite3.connect(DB_PATH)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        g.db = conn
    return g.db


@app.teardown_appcontext
def close_db(exception=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    db = sqlite3.connect(DB_PATH)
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
            amount REAL NOT NULL CHECK (amount > 0),
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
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
    user = db.execute(
        "SELECT id, username, email, amount FROM users WHERE id = ?",
        (user_id,),
    ).fetchone()
    if user is None:
        session.clear()
    return user


def parse_transfer_amount(raw_amount):
    """Validate and parse a transfer amount into a positive Decimal with <= 2 decimal places."""
    if raw_amount is None or str(raw_amount).strip() == "":
        raise TransferError("Please enter a transfer amount.")
    try:
        amount = Decimal(str(raw_amount).strip())
    except InvalidOperation as exc:
        raise TransferError("Invalid transfer amount.") from exc

    if not amount.is_finite():
        raise TransferError("Invalid transfer amount.")
    if amount <= Decimal("0"):
        raise TransferError("Transfer amount must be greater than zero.")
    if amount.as_tuple().exponent < -2:
        raise TransferError("Transfer amount cannot have more than 2 decimal places.")

    return amount.quantize(Decimal("0.01"))


def transfer_funds(db, sender_id, recipient_email, raw_amount):
    """
    Atomically transfer funds from sender_id to the user matching recipient_email.

    Raises TransferError if validation fails, the recipient does not exist,
    the sender tries to transfer to themselves, or the sender has insufficient funds.
    """
    amount = parse_transfer_amount(raw_amount)
    recipient_email = (recipient_email or "").strip().lower()
    if not recipient_email:
        raise TransferError("Please enter a recipient email address.")

    amount_float = float(amount)
    original_isolation = db.isolation_level
    try:
        # Use explicit IMMEDIATE transaction to prevent concurrent double-spend races.
        if db.in_transaction:
            db.commit()
        db.isolation_level = None
        db.execute("BEGIN IMMEDIATE")

        sender = db.execute(
            "SELECT id, username, email, amount FROM users WHERE id = ?",
            (sender_id,),
        ).fetchone()
        if sender is None:
            raise TransferError("Sender account not found.")

        recipient = db.execute(
            "SELECT id, username, email FROM users WHERE LOWER(email) = ?",
            (recipient_email,),
        ).fetchone()
        if recipient is None:
            raise TransferError("Recipient account not found.")

        if recipient["id"] == sender["id"]:
            raise TransferError("You cannot transfer funds to yourself.")

        debit = db.execute(
            """
            UPDATE users
            SET amount = ROUND(amount - ?, 2)
            WHERE id = ? AND amount >= ?
            """,
            (amount_float, sender["id"], amount_float),
        )
        if debit.rowcount != 1:
            raise TransferError("Insufficient funds for this transfer.")

        db.execute(
            """
            UPDATE users
            SET amount = ROUND(amount + ?, 2)
            WHERE id = ?
            """,
            (amount_float, recipient["id"]),
        )

        db.execute(
            """
            INSERT INTO transactions (sender_id, recipient_id, amount)
            VALUES (?, ?, ?)
            """,
            (sender["id"], recipient["id"], amount_float),
        )

        db.execute("COMMIT")
        return {
            "amount": amount,
            "recipient_username": recipient["username"],
            "recipient_email": recipient["email"],
        }
    except Exception:
        if db.in_transaction:
            db.execute("ROLLBACK")
        raise
    finally:
        db.isolation_level = original_isolation


@app.route("/")
def index():
    current_user = get_current_user()
    return render_template("index.html", current_user=current_user)


@app.route("/register", methods=["GET", "POST"])
def register():
    if get_current_user() is not None:
        return redirect(url_for("user"))

    if request.method == "POST":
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
                        DEFAULT_STARTING_BALANCE,
                    ),
                )
                db.commit()
                session.clear()
                session["user"] = cursor.lastrowid
                flash("Account created successfully!", "success")
                return redirect(url_for("user"))
            except sqlite3.IntegrityError:
                error = "Username or email is already registered."

        flash(error, "error")

    return render_template("register.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if get_current_user() is not None:
        return redirect(url_for("user"))

    if request.method == "POST":
        identifier = request.form.get("identifier", "").strip()
        password = request.form.get("password", "")

        db = get_db()
        account = db.execute(
            """
            SELECT id, username, email, password
            FROM users
            WHERE username = ? OR LOWER(email) = ?
            """,
            (identifier, identifier.lower()),
        ).fetchone()

        if account is None or not check_password_hash(account["password"], password):
            flash("Invalid username/email or password.", "error")
        else:
            session.clear()
            session["user"] = account["id"]
            flash("Logged in successfully.", "success")
            return redirect(url_for("user"))

    return render_template("login.html")


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("index"))


@app.route("/user")
def user():
    current_user = get_current_user()
    if current_user is None:
        flash("Please log in to view your profile.", "error")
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
        LIMIT 20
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
        return "Unauthorized", 401

    raw_amount = request.form.get("amount")
    recipient_email = request.form.get("email")

    try:
        result = transfer_funds(
            get_db(),
            sender_id=current_user["id"],
            recipient_email=recipient_email,
            raw_amount=raw_amount,
        )
        flash(
            f"Successfully transferred ${result['amount']:.2f} to {result['recipient_email']}.",
            "success",
        )
    except TransferError as exc:
        flash(str(exc), "error")

    return redirect(url_for("user"))


init_db()

if __name__ == "__main__":
    app.run()
