import os
import re
import secrets
import sqlite3
import uuid
from decimal import Decimal, InvalidOperation
from functools import wraps

import click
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
app.config.from_mapping(
    # Set SECRET_KEY in the environment for anything beyond local development;
    # the random fallback means sessions are invalidated on every restart.
    SECRET_KEY=os.environ.get("SECRET_KEY") or secrets.token_hex(32),
    DATABASE=os.environ.get("DATABASE", os.path.join(app.root_path, "bank.db")),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("SESSION_COOKIE_SECURE") == "1",
)

MAX_TRANSFER_CENTS = 1_000_000_00  # 1,000,000.00 per transfer
MAX_NOTE_LENGTH = 140
USERNAME_RE = re.compile(r"^[A-Za-z0-9_]{3,32}$")
MIN_PASSWORD_LENGTH = 8


# --------------------------------------------------------------------------- #
# Database
# --------------------------------------------------------------------------- #

def get_db():
    if "db" not in g:
        # isolation_level=None -> we control transactions explicitly (BEGIN/COMMIT).
        g.db = sqlite3.connect(app.config["DATABASE"], isolation_level=None)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
        g.db.execute("PRAGMA busy_timeout = 5000")
    return g.db


@app.teardown_appcontext
def close_db(_exc):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    with app.open_resource("schema.sql") as f:
        get_db().executescript(f.read().decode("utf-8"))


@app.cli.command("init-db")
def init_db_command():
    """Create the database tables (safe to run repeatedly)."""
    init_db()
    click.echo("Initialized the database.")


@app.cli.command("seed-demo")
def seed_demo_command():
    """Create demo users 'alice' and 'bob' with 1,000.00 each."""
    init_db()
    db = get_db()
    for name in ("alice", "bob"):
        db.execute(
            "INSERT OR IGNORE INTO users (username, password_hash, balance_cents)"
            " VALUES (?, ?, ?)",
            (name, generate_password_hash("password123"), 1000_00),
        )
    click.echo("Demo users: alice / password123, bob / password123")


# --------------------------------------------------------------------------- #
# Money helpers
# --------------------------------------------------------------------------- #

class TransferError(Exception):
    """Raised when a transfer is rejected; the message is safe to show users."""


def parse_amount(raw):
    """Convert user input like '12.50' into integer cents, or raise TransferError."""
    try:
        amount = Decimal((raw or "").strip())
    except InvalidOperation:
        raise TransferError("Enter a valid amount, e.g. 25.00.")
    if not amount.is_finite():
        raise TransferError("Enter a valid amount, e.g. 25.00.")
    if amount <= 0:
        raise TransferError("Amount must be greater than zero.")
    if amount > Decimal(MAX_TRANSFER_CENTS) / 100:  # compare, don't multiply: avoids overflow on 1e999999
        raise TransferError(
            f"Amount cannot exceed {format_cents(MAX_TRANSFER_CENTS)} per transfer."
        )
    if amount != amount.quantize(Decimal("0.01")):
        raise TransferError("Amount can have at most two decimal places.")
    return int(amount * 100)


@app.template_filter("money")
def format_cents(cents):
    sign = "-" if cents < 0 else ""
    whole, frac = divmod(abs(cents), 100)
    return f"{sign}{whole:,}.{frac:02d}"


# --------------------------------------------------------------------------- #
# Core transfer logic
# --------------------------------------------------------------------------- #

def transfer_funds(sender_id, recipient_username, amount_cents, idempotency_key, note=""):
    """Atomically move `amount_cents` from sender to recipient.

    Returns the new transfer id. Raises TransferError if the transfer is
    rejected; in that case no balances are changed.
    """
    if amount_cents <= 0:
        raise TransferError("Amount must be greater than zero.")

    db = get_db()
    # BEGIN IMMEDIATE takes the write lock up front, so two concurrent transfers
    # from the same account cannot both read the old balance and overspend.
    db.execute("BEGIN IMMEDIATE")
    try:
        recipient = db.execute(
            "SELECT id FROM users WHERE username = ?", (recipient_username,)
        ).fetchone()
        if recipient is None:
            raise TransferError("Recipient not found.")
        if recipient["id"] == sender_id:
            raise TransferError("You cannot transfer money to yourself.")

        already_done = db.execute(
            "SELECT id FROM transfers WHERE sender_id = ? AND idempotency_key = ?",
            (sender_id, idempotency_key),
        ).fetchone()
        if already_done is not None:
            raise TransferError("This transfer has already been submitted.")

        # Conditional debit: only succeeds if the balance covers the amount.
        debited = db.execute(
            "UPDATE users SET balance_cents = balance_cents - ?"
            " WHERE id = ? AND balance_cents >= ?",
            (amount_cents, sender_id, amount_cents),
        )
        if debited.rowcount != 1:
            raise TransferError("Insufficient funds.")

        db.execute(
            "UPDATE users SET balance_cents = balance_cents + ? WHERE id = ?",
            (amount_cents, recipient["id"]),
        )
        cur = db.execute(
            "INSERT INTO transfers"
            " (sender_id, recipient_id, amount_cents, note, idempotency_key)"
            " VALUES (?, ?, ?, ?, ?)",
            (sender_id, recipient["id"], amount_cents, note, idempotency_key),
        )
        db.execute("COMMIT")
        return cur.lastrowid
    except BaseException:
        db.execute("ROLLBACK")
        raise


# --------------------------------------------------------------------------- #
# Auth & CSRF
# --------------------------------------------------------------------------- #

@app.before_request
def load_logged_in_user():
    user_id = session.get("user_id")
    g.user = None
    if user_id is not None:
        g.user = get_db().execute(
            "SELECT id, username, balance_cents FROM users WHERE id = ?", (user_id,)
        ).fetchone()
        if g.user is None:  # account no longer exists
            session.clear()


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.user is None:
            flash("Please log in first.", "error")
            return redirect(url_for("login", next=request.path))
        return view(*args, **kwargs)
    return wrapped


def csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


app.jinja_env.globals["csrf_token"] = csrf_token


@app.before_request
def csrf_protect():
    if request.method in ("POST", "PUT", "PATCH", "DELETE"):
        expected = session.get("csrf_token")
        sent = request.form.get("csrf_token", "")
        if not expected or not secrets.compare_digest(expected, sent):
            abort(400, description="Invalid or missing CSRF token.")


def is_safe_next(target):
    # Only allow local paths to avoid open redirects.
    return bool(target) and target.startswith("/") and not target.startswith("//")


# --------------------------------------------------------------------------- #
# Routes
# --------------------------------------------------------------------------- #

@app.route("/")
def index():
    return render_template("index.html")


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        error = None
        if not USERNAME_RE.match(username):
            error = "Username must be 3-32 letters, digits or underscores."
        elif len(password) < MIN_PASSWORD_LENGTH:
            error = f"Password must be at least {MIN_PASSWORD_LENGTH} characters."
        else:
            try:
                get_db().execute(
                    "INSERT INTO users (username, password_hash) VALUES (?, ?)",
                    (username, generate_password_hash(password)),
                )
            except sqlite3.IntegrityError:
                error = "That username is already taken."
        if error is None:
            flash("Account created. Please log in.", "success")
            return redirect(url_for("login"))
        flash(error, "error")
    return render_template("register.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = get_db().execute(
            "SELECT id, password_hash FROM users WHERE username = ?", (username,)
        ).fetchone()
        if user is None or not check_password_hash(user["password_hash"], password):
            flash("Invalid username or password.", "error")
        else:
            session.clear()  # prevent session fixation
            session["user_id"] = user["id"]
            next_url = request.args.get("next")
            return redirect(next_url if is_safe_next(next_url) else url_for("user"))
    return render_template("login.html")


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("index"))


@app.route("/user")
@login_required
def user():
    history = get_db().execute(
        """
        SELECT t.amount_cents, t.note, t.created_at,
               t.sender_id = :me AS outgoing,
               CASE WHEN t.sender_id = :me THEN r.username ELSE s.username END
                   AS counterparty
        FROM transfers t
        JOIN users s ON s.id = t.sender_id
        JOIN users r ON r.id = t.recipient_id
        WHERE t.sender_id = :me OR t.recipient_id = :me
        ORDER BY t.id DESC
        LIMIT 20
        """,
        {"me": g.user["id"]},
    ).fetchall()
    return render_template(
        "user.html",
        history=history,
        idempotency_key=uuid.uuid4().hex,
        max_note_length=MAX_NOTE_LENGTH,
    )


@app.route("/transfer", methods=["POST"])
@login_required
def transfer():
    recipient = request.form.get("recipient", "").strip()
    note = request.form.get("note", "").strip()
    idempotency_key = request.form.get("idempotency_key", "")

    try:
        if not recipient:
            raise TransferError("Enter a recipient.")
        if len(note) > MAX_NOTE_LENGTH:
            raise TransferError(f"Note must be at most {MAX_NOTE_LENGTH} characters.")
        if not re.fullmatch(r"[0-9a-f]{32}", idempotency_key):
            raise TransferError("Invalid form submission; please try again.")
        amount_cents = parse_amount(request.form.get("amount"))
        transfer_funds(g.user["id"], recipient, amount_cents, idempotency_key, note)
    except TransferError as e:
        flash(str(e), "error")
    else:
        flash(f"Sent {format_cents(amount_cents)} to {recipient}.", "success")
    # Post/Redirect/Get so refreshing the page doesn't resubmit the form.
    return redirect(url_for("user"))


if __name__ == "__main__":
    with app.app_context():
        init_db()
    app.run()
