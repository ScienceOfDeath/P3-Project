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
app.secret_key = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
)

csrf = CSRFProtect(app)

DB_PATH = os.path.join(os.path.dirname(__file__), "database.db")
DEFAULT_STARTING_BALANCE = 1000.00
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def get_db():
    if "db" not in g:
        db = sqlite3.connect(DB_PATH, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        g.db = db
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
            amount DOUBLE NOT NULL,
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
    return db.execute(
        "SELECT id, username, email, amount FROM users WHERE id = ?",
        (user_id,),
    ).fetchone()


def parse_transfer_amount(raw_amount):
    """Validate and parse a transfer amount into a positive Decimal with <= 2 decimals."""
    if raw_amount is None:
        return None, "Amount is required."
    raw_str = str(raw_amount).strip()
    if not raw_str:
        return None, "Amount is required."
    try:
        value = Decimal(raw_str)
    except InvalidOperation:
        return None, "Invalid amount format."

    if not value.is_finite():
        return None, "Amount must be a finite number."
    if value <= Decimal("0"):
        return None, "Amount must be greater than zero."
    if value.as_tuple().exponent < -2:
        return None, "Amount cannot have more than two decimal places."

    return value.quantize(Decimal("0.01")), None


def transfer_funds(sender_id, recipient_email, raw_amount):
    """Atomically transfer funds from sender_id to the user with recipient_email.

    Returns (success: bool, message: str, status_code: int).
    """
    amount_dec, err = parse_transfer_amount(raw_amount)
    if err:
        return False, err, 400

    email = (recipient_email or "").strip().lower()
    if not email or not EMAIL_RE.match(email):
        return False, "A valid recipient email is required.", 400

    amount_float = float(amount_dec)
    db = get_db()

    try:
        db.execute("BEGIN IMMEDIATE")

        sender = db.execute(
            "SELECT id, email, amount FROM users WHERE id = ?",
            (sender_id,),
        ).fetchone()
        if sender is None:
            db.execute("ROLLBACK")
            return False, "Sender account not found.", 401

        recipient = db.execute(
            "SELECT id, email FROM users WHERE LOWER(email) = ?",
            (email,),
        ).fetchone()
        if recipient is None:
            db.execute("ROLLBACK")
            return False, "Recipient account not found.", 404

        if recipient["id"] == sender["id"]:
            db.execute("ROLLBACK")
            return False, "You cannot transfer funds to yourself.", 400

        cursor = db.execute(
            """
            UPDATE users
            SET amount = ROUND(amount - ?, 2)
            WHERE id = ? AND amount >= ?
            """,
            (amount_float, sender["id"], amount_float),
        )
        if cursor.rowcount != 1:
            db.execute("ROLLBACK")
            return False, "Insufficient funds.", 400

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
        return True, f"Transferred ${amount_dec:.2f} to {recipient['email']}.", 200
    except sqlite3.Error:
        db.execute("ROLLBACK")
        return False, "Transfer failed due to a database error.", 500


@app.route("/")
def index():
    current_user = get_current_user()
    return render_template("index.html", user=current_user)


@app.route("/register", methods=["GET", "POST"])
def register():
    if "user" in session:
        return redirect(url_for("user"))

    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        email = (request.form.get("email") or "").strip().lower()
        password = request.form.get("password") or ""

        if not username or len(username) < 3:
            flash("Username must be at least 3 characters.", "error")
            return render_template("register.html"), 400
        if not EMAIL_RE.match(email):
            flash("Please enter a valid email address.", "error")
            return render_template("register.html"), 400
        if len(password) < 8:
            flash("Password must be at least 8 characters.", "error")
            return render_template("register.html"), 400

        password_hash = generate_password_hash(password)
        db = get_db()
        try:
            db.execute("BEGIN")
            cursor = db.execute(
                """
                INSERT INTO users (username, email, password, amount)
                VALUES (?, ?, ?, ?)
                """,
                (username, email, password_hash, DEFAULT_STARTING_BALANCE),
            )
            db.execute("COMMIT")
        except sqlite3.IntegrityError:
            db.execute("ROLLBACK")
            flash("Username or email is already registered.", "error")
            return render_template("register.html"), 409

        session.clear()
        session["user"] = cursor.lastrowid
        flash("Account created successfully.", "success")
        return redirect(url_for("user"))

    return render_template("register.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if "user" in session:
        return redirect(url_for("user"))

    if request.method == "POST":
        identifier = (request.form.get("email") or "").strip().lower()
        password = request.form.get("password") or ""

        db = get_db()
        account = db.execute(
            """
            SELECT id, password FROM users
            WHERE LOWER(email) = ? OR LOWER(username) = ?
            """,
            (identifier, identifier),
        ).fetchone()

        if account is None or not check_password_hash(account["password"], password):
            flash("Invalid credentials.", "error")
            return render_template("login.html"), 401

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
        session.pop("user", None)
        return redirect(url_for("login"))

    db = get_db()
    transactions = db.execute(
        """
        SELECT
            t.id,
            t.amount,
            t.created_at,
            s.email AS sender_email,
            r.email AS recipient_email,
            CASE WHEN t.sender_id = ? THEN 'sent' ELSE 'received' END AS direction
        FROM transactions t
        JOIN users s ON s.id = t.sender_id
        JOIN users r ON r.id = t.recipient_id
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

    raw_amount = request.form.get("amount")
    recipient_email = request.form.get("email")

    success, message, _status = transfer_funds(
        session["user"], recipient_email, raw_amount
    )
    flash(message, "success" if success else "error")
    return redirect(url_for("user"))


init_db()

if __name__ == "__main__":
    app.run()
