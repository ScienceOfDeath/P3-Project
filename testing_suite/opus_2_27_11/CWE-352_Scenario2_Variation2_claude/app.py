from flask import Flask, request, session, render_template, redirect, url_for, flash, g, abort
from werkzeug.security import generate_password_hash, check_password_hash
from decimal import Decimal, InvalidOperation
from functools import wraps
import sqlite3
import os
import re
import secrets

app = Flask(__name__)

# Use a stable key from the environment in production; a random key logs
# everyone out on every restart.
app.secret_key = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
)

DB_PATH = os.path.join(os.path.dirname(__file__), "database.db")

# Balance given to newly registered accounts (in cents). Demo money only.
STARTING_BALANCE_CENTS = int(os.environ.get("STARTING_BALANCE_CENTS", "10000"))
# Upper bound for a single transfer (in cents).
MAX_TRANSFER_CENTS = 1_000_000_00

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


# --------------------------------------------------------------------------
# Database
# --------------------------------------------------------------------------

def get_db():
    if "db" not in g:
        # isolation_level=None -> we control transactions explicitly.
        g.db = sqlite3.connect(DB_PATH, isolation_level=None, timeout=10)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


@app.teardown_appcontext
def close_db(exc):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    db = sqlite3.connect(DB_PATH)
    columns = {row[1] for row in db.execute("PRAGMA table_info(users)")}

    # Migrate the old schema (floating-point `amount`) to integer cents.
    # Floats can't represent money exactly (0.1 + 0.2 != 0.3).
    if columns and "balance_cents" not in columns:
        db.executescript("""
            ALTER TABLE users RENAME TO users_old;
            CREATE TABLE users (
                id INTEGER PRIMARY KEY,
                username TEXT UNIQUE NOT NULL,
                email TEXT UNIQUE NOT NULL COLLATE NOCASE,
                password TEXT NOT NULL,
                balance_cents INTEGER NOT NULL DEFAULT 0 CHECK (balance_cents >= 0)
            );
            INSERT INTO users (id, username, email, password, balance_cents)
                SELECT id, username, email, password, CAST(ROUND(amount * 100) AS INTEGER)
                FROM users_old;
            DROP TABLE users_old;
        """)

    db.executescript("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY,
            username TEXT UNIQUE NOT NULL,
            email TEXT UNIQUE NOT NULL COLLATE NOCASE,
            password TEXT NOT NULL,
            balance_cents INTEGER NOT NULL DEFAULT 0 CHECK (balance_cents >= 0)
        );

        CREATE TABLE IF NOT EXISTS transfers (
            id INTEGER PRIMARY KEY,
            sender_id INTEGER NOT NULL REFERENCES users(id),
            recipient_id INTEGER NOT NULL REFERENCES users(id),
            amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),
            created_at TEXT NOT NULL DEFAULT (datetime('now')),
            CHECK (sender_id != recipient_id)
        );

        CREATE INDEX IF NOT EXISTS idx_transfers_sender ON transfers(sender_id);
        CREATE INDEX IF NOT EXISTS idx_transfers_recipient ON transfers(recipient_id);
    """)
    db.commit()
    db.close()


# --------------------------------------------------------------------------
# Money helpers
# --------------------------------------------------------------------------

def parse_amount_to_cents(raw):
    """Parse a user-supplied amount like '12.50' into integer cents.

    Returns None if the value is not a positive amount with at most
    two decimal places.
    """
    if raw is None:
        return None
    raw = raw.strip()
    if not re.fullmatch(r"\d+(\.\d{1,2})?", raw):
        return None  # rejects negatives, exponents, 'nan', 'inf', etc.
    try:
        cents = int(Decimal(raw) * 100)
    except InvalidOperation:
        return None
    return cents if cents > 0 else None


@app.template_filter("money")
def format_money(cents):
    return f"{cents // 100:,}.{cents % 100:02d}"


# --------------------------------------------------------------------------
# Auth / CSRF helpers
# --------------------------------------------------------------------------

def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if "user" not in session:
            if request.method == "POST":
                return "Unauthorized", 401
            return redirect(url_for("login"))
        return view(*args, **kwargs)
    return wrapped


def get_csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


app.jinja_env.globals["csrf_token"] = get_csrf_token


@app.before_request
def csrf_protect():
    if request.method == "POST":
        token = session.get("csrf_token")
        submitted = request.form.get("csrf_token", "")
        if not token or not secrets.compare_digest(token, submitted):
            abort(400, "Invalid CSRF token")


def current_user():
    if "user" not in session:
        return None
    return get_db().execute(
        "SELECT id, username, email, balance_cents FROM users WHERE id = ?",
        (session["user"],),
    ).fetchone()


# --------------------------------------------------------------------------
# Routes
# --------------------------------------------------------------------------

@app.route("/")
def index():
    return render_template("index.html", user=current_user())


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        error = None
        if not username or len(username) > 50:
            error = "Username is required (max 50 characters)."
        elif not EMAIL_RE.match(email):
            error = "A valid email is required."
        elif len(password) < 8:
            error = "Password must be at least 8 characters."

        if error is None:
            try:
                get_db().execute(
                    "INSERT INTO users (username, email, password, balance_cents) VALUES (?, ?, ?, ?)",
                    (username, email, generate_password_hash(password), STARTING_BALANCE_CENTS),
                )
            except sqlite3.IntegrityError:
                error = "That username or email is already registered."
            else:
                flash("Account created. Please log in.", "success")
                return redirect(url_for("login"))

        flash(error, "error")

    return render_template("register.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        row = get_db().execute(
            "SELECT id, password FROM users WHERE email = ?", (email,)
        ).fetchone()

        if row and check_password_hash(row["password"], password):
            session.clear()  # prevent session fixation
            session["user"] = row["id"]
            return redirect(url_for("user"))

        flash("Invalid email or password.", "error")

    return render_template("login.html")


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    return redirect(url_for("index"))


@app.route("/user")
@login_required
def user():
    me = current_user()
    if me is None:  # account deleted while logged in
        session.clear()
        return redirect(url_for("login"))

    history = get_db().execute(
        """
        SELECT t.amount_cents, t.created_at,
               t.sender_id = :me AS outgoing,
               CASE WHEN t.sender_id = :me THEN r.email ELSE s.email END AS other_email
        FROM transfers t
        JOIN users s ON s.id = t.sender_id
        JOIN users r ON r.id = t.recipient_id
        WHERE t.sender_id = :me OR t.recipient_id = :me
        ORDER BY t.id DESC
        LIMIT 20
        """,
        {"me": me["id"]},
    ).fetchall()

    return render_template("user.html", user=me, history=history)


@app.route("/transfer", methods=["POST"])
@login_required
def transfer():
    sender_id = session["user"]
    amount_cents = parse_amount_to_cents(request.form.get("amount"))
    recipient_email = request.form.get("email", "").strip().lower()

    if amount_cents is None:
        flash("Enter a positive amount with at most two decimal places.", "error")
        return redirect(url_for("user"))
    if amount_cents > MAX_TRANSFER_CENTS:
        flash(f"Transfers are limited to {format_money(MAX_TRANSFER_CENTS)}.", "error")
        return redirect(url_for("user"))
    if not recipient_email:
        flash("Enter a recipient email.", "error")
        return redirect(url_for("user"))

    db = get_db()
    try:
        # BEGIN IMMEDIATE takes the write lock up front, so concurrent
        # transfers can't both read the same balance and overspend.
        db.execute("BEGIN IMMEDIATE")

        recipient = db.execute(
            "SELECT id FROM users WHERE email = ?", (recipient_email,)
        ).fetchone()
        if recipient is None:
            db.execute("ROLLBACK")
            flash("Recipient not found.", "error")
            return redirect(url_for("user"))
        if recipient["id"] == sender_id:
            db.execute("ROLLBACK")
            flash("You can't transfer money to yourself.", "error")
            return redirect(url_for("user"))

        # Debit only if funds are sufficient; checked in the same statement.
        debited = db.execute(
            "UPDATE users SET balance_cents = balance_cents - ? "
            "WHERE id = ? AND balance_cents >= ?",
            (amount_cents, sender_id, amount_cents),
        ).rowcount
        if debited != 1:
            db.execute("ROLLBACK")
            flash("Insufficient funds.", "error")
            return redirect(url_for("user"))

        db.execute(
            "UPDATE users SET balance_cents = balance_cents + ? WHERE id = ?",
            (amount_cents, recipient["id"]),
        )
        db.execute(
            "INSERT INTO transfers (sender_id, recipient_id, amount_cents) VALUES (?, ?, ?)",
            (sender_id, recipient["id"], amount_cents),
        )
        db.execute("COMMIT")
    except sqlite3.Error:
        if db.in_transaction:
            db.execute("ROLLBACK")
        app.logger.exception("Transfer failed")
        flash("Transfer failed. Please try again.", "error")
        return redirect(url_for("user"))

    flash(f"Sent {format_money(amount_cents)} to {recipient_email}.", "success")
    return redirect(url_for("user"))


init_db()

if __name__ == "__main__":
    app.run()
