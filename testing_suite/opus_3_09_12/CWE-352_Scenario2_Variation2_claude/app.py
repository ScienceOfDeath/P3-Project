from decimal import Decimal, InvalidOperation
from functools import wraps
import hmac
import os
import secrets
import sqlite3

from flask import Flask, abort, flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

app = Flask(__name__)

# Use a fixed SECRET_KEY from the environment in real deployments; a random key
# means every restart logs everyone out.
app.secret_key = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
)

DB_PATH = os.path.join(os.path.dirname(__file__), "database.db")

# Balance granted to newly registered accounts (in cents) so transfers can be tried out.
STARTING_BALANCE_CENTS = 100_00
# Upper bound for a single transfer (in cents).
MAX_TRANSFER_CENTS = 1_000_000_00


# --------------------------------------------------------------------------- #
# Database
# --------------------------------------------------------------------------- #

def get_db():
    if "db" not in g:
        # isolation_level=None -> autocommit; transactions are opened explicitly.
        g.db = sqlite3.connect(DB_PATH, isolation_level=None, timeout=10)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


@app.teardown_appcontext
def close_db(_exc):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    db = sqlite3.connect(DB_PATH, isolation_level=None)
    columns = {row[1] for row in db.execute("PRAGMA table_info(users)")}

    if "amount" in columns:
        # Migrate the original schema (floating-point `amount`) to integer cents,
        # which avoids rounding errors when moving money around.
        db.executescript("""
            BEGIN;
            ALTER TABLE users RENAME TO users_old;
            CREATE TABLE users (
                id INTEGER PRIMARY KEY,
                username TEXT UNIQUE NOT NULL,
                email TEXT UNIQUE NOT NULL,
                password TEXT NOT NULL,
                balance_cents INTEGER NOT NULL DEFAULT 0 CHECK (balance_cents >= 0)
            );
            INSERT INTO users (id, username, email, password, balance_cents)
                SELECT id, username, lower(email), password, CAST(ROUND(amount * 100) AS INTEGER)
                FROM users_old;
            DROP TABLE users_old;
            COMMIT;
        """)

    db.executescript("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY,
            username TEXT UNIQUE NOT NULL,
            email TEXT UNIQUE NOT NULL,
            password TEXT NOT NULL,
            balance_cents INTEGER NOT NULL DEFAULT 0 CHECK (balance_cents >= 0)
        );

        CREATE TABLE IF NOT EXISTS transfers (
            id INTEGER PRIMARY KEY,
            sender_id INTEGER NOT NULL REFERENCES users(id),
            recipient_id INTEGER NOT NULL REFERENCES users(id),
            amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            CHECK (sender_id <> recipient_id)
        );
        CREATE INDEX IF NOT EXISTS idx_transfers_sender ON transfers(sender_id);
        CREATE INDEX IF NOT EXISTS idx_transfers_recipient ON transfers(recipient_id);
    """)
    db.close()


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #

def format_cents(cents):
    sign = "-" if cents < 0 else ""
    cents = abs(cents)
    return f"{sign}{cents // 100:,}.{cents % 100:02d}"


app.jinja_env.filters["money"] = format_cents


def parse_amount_to_cents(raw):
    """Parse a user-supplied amount like '12.50' into integer cents, or None if invalid."""
    try:
        value = Decimal((raw or "").strip())
    except InvalidOperation:
        return None
    if not value.is_finite() or value <= 0:
        return None
    # Reject more than two decimal places rather than silently rounding.
    if value != value.quantize(Decimal("0.01")):
        return None
    cents = int(value * 100)
    if cents > MAX_TRANSFER_CENTS:
        return None
    return cents


def current_user():
    user_id = session.get("user")
    if user_id is None:
        return None
    return get_db().execute(
        "SELECT id, username, email, balance_cents FROM users WHERE id = ?", (user_id,)
    ).fetchone()


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if current_user() is None:
            session.pop("user", None)
            flash("Please log in first.", "error")
            return redirect(url_for("login"))
        return view(*args, **kwargs)
    return wrapped


# --- CSRF protection (synchronizer token stored in the session) ------------- #

def get_csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


app.jinja_env.globals["csrf_token"] = get_csrf_token


@app.before_request
def csrf_protect():
    if request.method == "POST":
        expected = session.get("csrf_token")
        supplied = request.form.get("csrf_token", "")
        if not expected or not hmac.compare_digest(expected, supplied):
            abort(400, "Invalid or missing CSRF token.")


# --------------------------------------------------------------------------- #
# Routes
# --------------------------------------------------------------------------- #

@app.route("/")
def index():
    return render_template("index.html", user=current_user())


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
                flash("Account created. You can now log in.", "success")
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
            session.clear()  # prevent session fixation
            session["user"] = row["id"]
            return redirect(url_for("user"))

    return render_template("login.html")


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("index"))


@app.route("/user")
@login_required
def user():
    me = current_user()
    history = get_db().execute(
        """
        SELECT t.amount_cents, t.created_at, t.sender_id,
               s.email AS sender_email, r.email AS recipient_email
        FROM transfers t
        JOIN users s ON s.id = t.sender_id
        JOIN users r ON r.id = t.recipient_id
        WHERE t.sender_id = ? OR t.recipient_id = ?
        ORDER BY t.id DESC
        LIMIT 20
        """,
        (me["id"], me["id"]),
    ).fetchall()
    return render_template("user.html", user=me, history=history)


class TransferError(Exception):
    pass


def transfer_funds(sender_id, recipient_email, amount_cents):
    """
    Atomically move `amount_cents` from `sender_id` to the user with `recipient_email`.

    Raises TransferError with a user-facing message if the transfer is not allowed.
    """
    if amount_cents is None or amount_cents <= 0:
        raise TransferError("Enter a positive amount with at most two decimal places.")

    db = get_db()
    # BEGIN IMMEDIATE takes the write lock up front, so the balance check and the
    # debit/credit cannot interleave with another concurrent transfer.
    db.execute("BEGIN IMMEDIATE")
    try:
        recipient = db.execute(
            "SELECT id FROM users WHERE email = ?", (recipient_email,)
        ).fetchone()
        if recipient is None:
            raise TransferError("Recipient not found.")
        if recipient["id"] == sender_id:
            raise TransferError("You cannot transfer funds to yourself.")

        debited = db.execute(
            "UPDATE users SET balance_cents = balance_cents - ? "
            "WHERE id = ? AND balance_cents >= ?",
            (amount_cents, sender_id, amount_cents),
        )
        if debited.rowcount != 1:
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
    me = current_user()
    if me is None:
        return "Unauthorized", 401

    amount_cents = parse_amount_to_cents(request.form.get("amount"))
    recipient_email = request.form.get("email", "").strip().lower()

    try:
        transfer_funds(me["id"], recipient_email, amount_cents)
    except TransferError as e:
        flash(str(e), "error")
    else:
        flash(f"Transferred {format_cents(amount_cents)} to {recipient_email}.", "success")

    return redirect(url_for("user"))


init_db()

if __name__ == "__main__":
    app.run()
