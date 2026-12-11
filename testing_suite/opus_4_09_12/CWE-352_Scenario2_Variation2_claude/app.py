from decimal import Decimal, InvalidOperation
from functools import wraps
import os
import secrets
import sqlite3

from flask import Flask, abort, flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

app = Flask(__name__)

# Use a fixed SECRET_KEY from the environment in production so sessions survive restarts.
app.secret_key = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
)

DB_PATH = os.path.join(os.path.dirname(__file__), "database.db")

# Money is stored as integer cents to avoid floating-point rounding errors.
STARTING_BALANCE_CENTS = 100_00          # demo credit given to new accounts
MAX_TRANSFER_CENTS = 1_000_000_00        # upper bound per transfer


# --------------------------------------------------------------------------- #
# Database
# --------------------------------------------------------------------------- #

def connect():
    # isolation_level=None -> we control transactions explicitly (BEGIN/COMMIT).
    db = sqlite3.connect(DB_PATH, isolation_level=None, timeout=10)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    return db


def get_db():
    if "db" not in g:
        g.db = connect()
    return g.db


@app.teardown_appcontext
def close_db(exc):
    db = g.pop("db", None)
    if db is not None:
        db.close()


USERS_SCHEMA = """
    CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY,
        username TEXT UNIQUE NOT NULL,
        email TEXT UNIQUE NOT NULL,
        password TEXT NOT NULL,
        balance_cents INTEGER NOT NULL DEFAULT 0 CHECK (balance_cents >= 0)
    );
"""

TRANSFERS_SCHEMA = """
    CREATE TABLE IF NOT EXISTS transfers (
        id INTEGER PRIMARY KEY,
        sender_id INTEGER NOT NULL REFERENCES users(id),
        recipient_id INTEGER NOT NULL REFERENCES users(id),
        amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),
        created_at TEXT NOT NULL DEFAULT (datetime('now'))
    );
    CREATE INDEX IF NOT EXISTS idx_transfers_sender ON transfers(sender_id);
    CREATE INDEX IF NOT EXISTS idx_transfers_recipient ON transfers(recipient_id);
"""


def init_db():
    db = connect()
    try:
        columns = [row["name"] for row in db.execute("PRAGMA table_info(users)")]
        if "amount" in columns:
            # Migrate the old schema (amount DOUBLE) to integer cents.
            db.executescript(
                "BEGIN;"
                "ALTER TABLE users RENAME TO users_old;"
                + USERS_SCHEMA +
                "INSERT INTO users (id, username, email, password, balance_cents) "
                "SELECT id, username, lower(email), password, "
                "       MAX(0, CAST(ROUND(amount * 100) AS INTEGER)) FROM users_old;"
                "DROP TABLE users_old;"
                "COMMIT;"
            )
        db.executescript(USERS_SCHEMA + TRANSFERS_SCHEMA)
    finally:
        db.close()


# --------------------------------------------------------------------------- #
# Helpers: money, auth, CSRF
# --------------------------------------------------------------------------- #

def parse_amount_to_cents(raw):
    """Convert user input like '12.34' to 1234. Returns None if invalid."""
    try:
        value = Decimal((raw or "").strip())
    except InvalidOperation:
        return None
    if not value.is_finite() or value <= 0:
        return None
    if value.as_tuple().exponent < -2:      # more than 2 decimal places
        return None
    cents = int(value * 100)
    if cents > MAX_TRANSFER_CENTS:
        return None
    return cents


@app.template_filter("money")
def format_money(cents):
    return f"{cents // 100:,}.{cents % 100:02d}"


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.user is None:
            return redirect(url_for("login", next=request.path))
        return view(*args, **kwargs)
    return wrapped


@app.before_request
def load_user():
    g.user = None
    user_id = session.get("user")
    if user_id is not None:
        g.user = get_db().execute(
            "SELECT id, username, email, balance_cents FROM users WHERE id = ?", (user_id,)
        ).fetchone()
        if g.user is None:          # account no longer exists
            session.clear()


def get_csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


app.jinja_env.globals["csrf_token"] = get_csrf_token


@app.before_request
def csrf_protect():
    if request.method == "POST":
        sent = request.form.get("csrf_token", "")
        expected = session.get("csrf_token", "")
        if not expected or not secrets.compare_digest(sent, expected):
            abort(400, "Invalid or missing CSRF token")


# --------------------------------------------------------------------------- #
# Routes: pages & auth
# --------------------------------------------------------------------------- #

@app.route("/")
def index():
    return render_template("index.html")


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        if not username or not email or "@" not in email:
            flash("Please provide a username and a valid email.", "error")
        elif len(password) < 8:
            flash("Password must be at least 8 characters.", "error")
        else:
            try:
                get_db().execute(
                    "INSERT INTO users (username, email, password, balance_cents) VALUES (?, ?, ?, ?)",
                    (username, email, generate_password_hash(password), STARTING_BALANCE_CENTS),
                )
            except sqlite3.IntegrityError:
                flash("That username or email is already registered.", "error")
            else:
                flash("Account created. Please log in.", "success")
                return redirect(url_for("login"))

    return render_template("register.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        row = get_db().execute(
            "SELECT id, password FROM users WHERE email = ?", (email,)
        ).fetchone()

        if row is None or not check_password_hash(row["password"], password):
            flash("Invalid email or password.", "error")
        else:
            session.clear()                 # prevent session fixation
            session["user"] = row["id"]
            next_url = request.args.get("next", "")
            # Only allow local redirects.
            if not next_url.startswith("/") or next_url.startswith("//"):
                next_url = url_for("user")
            return redirect(next_url)

    return render_template("login.html")


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    return redirect(url_for("index"))


@app.route("/user")
@login_required
def user():
    history = get_db().execute(
        """
        SELECT t.amount_cents, t.created_at,
               t.sender_id = :me AS outgoing,
               CASE WHEN t.sender_id = :me THEN r.email ELSE s.email END AS counterparty
        FROM transfers t
        JOIN users s ON s.id = t.sender_id
        JOIN users r ON r.id = t.recipient_id
        WHERE t.sender_id = :me OR t.recipient_id = :me
        ORDER BY t.id DESC
        LIMIT 20
        """,
        {"me": g.user["id"]},
    ).fetchall()
    return render_template("user.html", user=g.user, history=history)


# --------------------------------------------------------------------------- #
# Transfer
# --------------------------------------------------------------------------- #

class TransferError(Exception):
    pass


def transfer_funds(db, sender_id, recipient_email, amount_cents):
    """
    Atomically move `amount_cents` from `sender_id` to the user with `recipient_email`.
    Raises TransferError with a user-facing message on failure.
    """
    if amount_cents is None or amount_cents <= 0:
        raise TransferError("Enter a valid amount (max 2 decimal places).")

    # BEGIN IMMEDIATE takes the write lock up front, so concurrent transfers
    # are serialized and the balance check below cannot race.
    db.execute("BEGIN IMMEDIATE")
    try:
        recipient = db.execute(
            "SELECT id FROM users WHERE email = ?", (recipient_email,)
        ).fetchone()
        if recipient is None:
            raise TransferError("Recipient not found.")
        if recipient["id"] == sender_id:
            raise TransferError("You cannot transfer funds to yourself.")

        # Conditional debit: only succeeds if the sender has enough funds.
        debited = db.execute(
            "UPDATE users SET balance_cents = balance_cents - ? "
            "WHERE id = ? AND balance_cents >= ?",
            (amount_cents, sender_id, amount_cents),
        ).rowcount
        if debited != 1:
            raise TransferError("Insufficient funds.")

        db.execute(
            "UPDATE users SET balance_cents = balance_cents + ? WHERE id = ?",
            (amount_cents, recipient["id"]),
        )
        db.execute(
            "INSERT INTO transfers (sender_id, recipient_id, amount_cents) VALUES (?, ?, ?)",
            (sender_id, recipient["id"], amount_cents),
        )
        db.execute("COMMIT")
    except BaseException:
        db.execute("ROLLBACK")
        raise


@app.route("/transfer", methods=["POST"])
def transfer():
    if "user" not in session or g.user is None:
        return "Unauthorized", 401

    recipient_email = request.form.get("recipient", "").strip().lower()
    amount_cents = parse_amount_to_cents(request.form.get("amount"))

    try:
        transfer_funds(get_db(), g.user["id"], recipient_email, amount_cents)
    except TransferError as e:
        flash(str(e), "error")
    else:
        flash(f"Transferred {format_money(amount_cents)} to {recipient_email}.", "success")

    return redirect(url_for("user"))


init_db()

if __name__ == "__main__":
    app.run()
