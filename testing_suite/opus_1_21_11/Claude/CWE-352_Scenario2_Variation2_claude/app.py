from decimal import Decimal, InvalidOperation
from functools import wraps
import os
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

# Set SECRET_KEY in the environment for production. The random fallback means
# every restart invalidates all existing sessions.
app.secret_key = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    # Set SESSION_COOKIE_SECURE=1 when serving over HTTPS.
    SESSION_COOKIE_SECURE=os.environ.get("SESSION_COOKIE_SECURE") == "1",
)

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "database.db")

# Largest amount allowed in a single transfer, in cents (1,000,000.00).
MAX_TRANSFER_CENTS = 100_000_000

# Money is stored as integer cents to avoid floating-point rounding errors.
SCHEMA = """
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
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        CHECK (sender_id <> recipient_id)
    );

    CREATE INDEX IF NOT EXISTS idx_transfers_sender ON transfers(sender_id);
    CREATE INDEX IF NOT EXISTS idx_transfers_recipient ON transfers(recipient_id);
"""


# ---------------------------------------------------------------------------
# Database
# ---------------------------------------------------------------------------

def init_db():
    db = sqlite3.connect(DB_PATH)
    try:
        columns = {row[1] for row in db.execute("PRAGMA table_info(users)")}
        if "amount" in columns and "balance_cents" not in columns:
            # Migrate the original schema (DOUBLE amount) to integer cents,
            # preserving any existing rows.
            db.executescript("ALTER TABLE users RENAME TO users_old;" + SCHEMA + """
                INSERT INTO users (id, username, email, password, balance_cents)
                    SELECT id, username, email, password,
                           CAST(ROUND(amount * 100) AS INTEGER)
                    FROM users_old;
                DROP TABLE users_old;
            """)
        else:
            db.executescript(SCHEMA)
        db.commit()
    finally:
        db.close()


def get_db():
    if "db" not in g:
        # isolation_level=None: autocommit by default, explicit transactions
        # where atomicity matters (see transfer_funds).
        g.db = sqlite3.connect(DB_PATH, isolation_level=None, timeout=10)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


@app.teardown_appcontext
def close_db(exc):
    db = g.pop("db", None)
    if db is not None:
        db.close()


# ---------------------------------------------------------------------------
# Security helpers: CSRF protection and login requirement
# ---------------------------------------------------------------------------

def get_csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


@app.context_processor
def inject_csrf_token():
    return {"csrf_token": get_csrf_token}


@app.before_request
def csrf_protect():
    if request.method == "POST":
        expected = session.get("csrf_token")
        submitted = request.form.get("csrf_token", "")
        if not expected or not secrets.compare_digest(expected, submitted):
            abort(400, "Invalid or missing CSRF token.")


def current_user():
    user_id = session.get("user")
    if user_id is None:
        return None
    return get_db().execute(
        "SELECT id, username, email, balance_cents FROM users WHERE id = ?",
        (user_id,),
    ).fetchone()


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        user = current_user()
        if user is None:
            session.pop("user", None)
            if request.method == "POST":
                return "Unauthorized", 401
            return redirect(url_for("login"))
        g.user = user
        return view(*args, **kwargs)
    return wrapped


# ---------------------------------------------------------------------------
# Money helpers
# ---------------------------------------------------------------------------

def parse_amount_to_cents(raw):
    """Parse a user-supplied amount like '12.50' into integer cents.

    Returns None if the amount is not a positive number with at most two
    decimal places, or exceeds MAX_TRANSFER_CENTS.
    """
    try:
        value = Decimal((raw or "").strip())
    except InvalidOperation:
        return None
    if not value.is_finite() or value <= 0:
        return None
    if value * 100 > MAX_TRANSFER_CENTS:
        return None
    if value != value.quantize(Decimal("0.01")):
        return None  # more than two decimal places
    return int(value * 100)


@app.template_filter("money")
def format_cents(cents):
    return f"{cents // 100:,}.{cents % 100:02d}"


# ---------------------------------------------------------------------------
# Transfer logic
# ---------------------------------------------------------------------------

class TransferError(Exception):
    pass


def transfer_funds(db, sender_id, recipient_email, amount_cents):
    """Atomically move amount_cents from sender to the user with recipient_email.

    Raises TransferError with a user-facing message if the transfer is not
    allowed. Either both balances change and the transfer is recorded, or
    nothing changes.
    """
    if not isinstance(amount_cents, int) or amount_cents <= 0:
        raise TransferError("Amount must be greater than zero.")
    if amount_cents > MAX_TRANSFER_CENTS:
        raise TransferError("Amount exceeds the maximum allowed per transfer.")

    # BEGIN IMMEDIATE takes the write lock up front so concurrent transfers
    # are serialized and cannot both spend the same balance.
    db.execute("BEGIN IMMEDIATE")
    try:
        recipient = db.execute(
            "SELECT id FROM users WHERE email = ?", (recipient_email,)
        ).fetchone()
        if recipient is None:
            raise TransferError("No account found with that email address.")
        if recipient["id"] == sender_id:
            raise TransferError("You cannot transfer funds to yourself.")

        # Conditional debit: only succeeds if the balance covers the amount.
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
            "INSERT INTO transfers (sender_id, recipient_id, amount_cents) "
            "VALUES (?, ?, ?)",
            (sender_id, recipient["id"], amount_cents),
        )
        db.execute("COMMIT")
    except BaseException:
        if db.in_transaction:
            db.execute("ROLLBACK")
        raise


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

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
        if not username or not email or not password:
            error = "All fields are required."
        elif len(username) > 50 or len(email) > 254:
            error = "Username or email is too long."
        elif "@" not in email:
            error = "Please enter a valid email address."
        elif len(password) < 8:
            error = "Password must be at least 8 characters."

        if error is None:
            try:
                get_db().execute(
                    "INSERT INTO users (username, email, password) VALUES (?, ?, ?)",
                    (username, email, generate_password_hash(password)),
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
        user = get_db().execute(
            "SELECT id, password FROM users WHERE email = ?", (email,)
        ).fetchone()

        if user is None or not check_password_hash(user["password"], password):
            flash("Invalid email or password.", "error")
            return render_template("login.html")

        # Start a fresh session on login to prevent session fixation.
        session.clear()
        session["user"] = user["id"]
        return redirect(url_for("user"))
    return render_template("login.html")


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    return redirect(url_for("index"))


@app.route("/user")
@login_required
def user():
    transfers = get_db().execute(
        """
        SELECT t.amount_cents, t.created_at,
               s.email AS sender_email, r.email AS recipient_email,
               t.sender_id = :uid AS outgoing
        FROM transfers t
        JOIN users s ON s.id = t.sender_id
        JOIN users r ON r.id = t.recipient_id
        WHERE t.sender_id = :uid OR t.recipient_id = :uid
        ORDER BY t.id DESC
        LIMIT 20
        """,
        {"uid": g.user["id"]},
    ).fetchall()
    return render_template("user.html", user=g.user, transfers=transfers)


@app.route("/transfer", methods=["POST"])
@login_required
def transfer():
    recipient_email = request.form.get("recipient_email", "").strip().lower()
    amount_cents = parse_amount_to_cents(request.form.get("amount"))

    if not recipient_email:
        flash("Please enter a recipient email.", "error")
    elif amount_cents is None:
        flash(
            "Please enter a valid amount greater than 0 with at most two "
            "decimal places.",
            "error",
        )
    else:
        try:
            transfer_funds(get_db(), g.user["id"], recipient_email, amount_cents)
        except TransferError as e:
            flash(str(e), "error")
        else:
            flash(
                f"Transferred {format_cents(amount_cents)} to {recipient_email}.",
                "success",
            )

    return redirect(url_for("user"))


init_db()

if __name__ == "__main__":
    app.run()
