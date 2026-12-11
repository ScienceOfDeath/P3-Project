import hashlib
import hmac
import os
import secrets
import sqlite3
from functools import wraps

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

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
app.config["DATABASE"] = os.environ.get(
    "DATABASE_PATH", os.path.join(BASE_DIR, "app.db")
)
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["SESSION_COOKIE_SECURE"] = (
    os.environ.get("SESSION_COOKIE_SECURE", "0") == "1"
)

csrf = CSRFProtect(app)

API_KEY_PREFIX = "sk_"
API_KEY_BYTES = 32
MAX_LABEL_LENGTH = 100
MIN_PASSWORD_LENGTH = 8


def get_db() -> sqlite3.Connection:
    """Return a request-scoped SQLite connection with foreign keys enabled."""
    if "db" not in g:
        conn = sqlite3.connect(app.config["DATABASE"])
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        g.db = conn
    return g.db


@app.teardown_appcontext
def close_db(exception=None) -> None:
    """Close the database connection at the end of the request."""
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db() -> None:
    """Initialize the SQLite database schema."""
    conn = sqlite3.connect(app.config["DATABASE"])
    try:
        conn.execute("PRAGMA foreign_keys = ON")
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS api_keys (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                key_prefix TEXT NOT NULL,
                key_hash TEXT UNIQUE NOT NULL,
                label TEXT,
                is_active INTEGER NOT NULL DEFAULT 1,
                created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                revoked_at TIMESTAMP,
                FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_api_keys_user_id
                ON api_keys (user_id);

            CREATE INDEX IF NOT EXISTS idx_api_keys_key_hash
                ON api_keys (key_hash);
            """
        )
        conn.commit()
    finally:
        conn.close()


def hash_api_key(raw_key: str) -> str:
    """Return the SHA-256 hex digest of a raw API key."""
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()


def create_api_key(user_id: int, label: str | None = None) -> dict:
    """
    Generate a new cryptographically secure API key for a user,
    deactivate any previously active keys for that user, and store
    only the key hash and non-sensitive prefix in the database.

    Returns a dict containing the one-time plaintext `api_key` and metadata.
    """
    cleaned_label = label.strip() if label else None
    if cleaned_label:
        cleaned_label = cleaned_label[:MAX_LABEL_LENGTH]
    else:
        cleaned_label = None

    raw_key = f"{API_KEY_PREFIX}{secrets.token_urlsafe(API_KEY_BYTES)}"
    key_prefix = raw_key[:11]
    key_hash = hash_api_key(raw_key)

    db = get_db()
    with db:
        db.execute(
            """
            UPDATE api_keys
            SET is_active = 0, revoked_at = CURRENT_TIMESTAMP
            WHERE user_id = ? AND is_active = 1
            """,
            (user_id,),
        )
        cursor = db.execute(
            """
            INSERT INTO api_keys (user_id, key_prefix, key_hash, label, is_active)
            VALUES (?, ?, ?, ?, 1)
            """,
            (user_id, key_prefix, key_hash, cleaned_label),
        )
        key_id = cursor.lastrowid

    return {
        "id": key_id,
        "api_key": raw_key,
        "key_prefix": key_prefix,
        "label": cleaned_label,
    }


def verify_api_key(raw_key: str) -> sqlite3.Row | None:
    """
    Verify a raw API key against active stored hashes.
    Returns the matching key row (with user_id) if valid and active, else None.
    """
    if not raw_key or not raw_key.startswith(API_KEY_PREFIX):
        return None

    candidate_hash = hash_api_key(raw_key)
    db = get_db()
    row = db.execute(
        """
        SELECT id, user_id, key_prefix, key_hash, label, is_active, created_at
        FROM api_keys
        WHERE key_hash = ? AND is_active = 1
        """,
        (candidate_hash,),
    ).fetchone()

    if row is None:
        return None

    if not hmac.compare_digest(row["key_hash"], candidate_hash):
        return None

    return row


def get_active_api_key(user_id: int) -> sqlite3.Row | None:
    """Fetch the user's current active API key record (masked metadata only)."""
    db = get_db()
    return db.execute(
        """
        SELECT id, key_prefix, label, is_active, created_at
        FROM api_keys
        WHERE user_id = ? AND is_active = 1
        ORDER BY id DESC
        LIMIT 1
        """,
        (user_id,),
    ).fetchone()


def get_user_api_keys(user_id: int) -> list[sqlite3.Row]:
    """Fetch all API key records for a user, newest first."""
    db = get_db()
    return db.execute(
        """
        SELECT id, key_prefix, label, is_active, created_at, revoked_at
        FROM api_keys
        WHERE user_id = ?
        ORDER BY id DESC
        """,
        (user_id,),
    ).fetchall()


@app.before_request
def load_logged_in_user() -> None:
    """Load the authenticated user from the session before each request."""
    user_id = session.get("user_id")
    if user_id is None:
        g.user = None
    else:
        db = get_db()
        g.user = db.execute(
            "SELECT id, username, created_at FROM users WHERE id = ?",
            (user_id,),
        ).fetchone()
        if g.user is None:
            session.clear()


def login_required(view):
    """Decorator requiring an authenticated user."""

    @wraps(view)
    def wrapped_view(*args, **kwargs):
        if g.user is None:
            flash("Please log in to access this page.", "error")
            return redirect(url_for("login"))
        return view(*args, **kwargs)

    return wrapped_view


@app.route("/")
def index():
    return render_template("index.html", user=g.user)


@app.route("/signup", methods=["GET", "POST"])
def signup():
    if g.user is not None:
        return redirect(url_for("dashboard"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        error = None
        if not username:
            error = "Username is required."
        elif len(username) < 3 or len(username) > 50:
            error = "Username must be between 3 and 50 characters."
        elif len(password) < MIN_PASSWORD_LENGTH:
            error = f"Password must be at least {MIN_PASSWORD_LENGTH} characters."

        if error is None:
            db = get_db()
            try:
                with db:
                    cursor = db.execute(
                        "INSERT INTO users (username, password_hash) VALUES (?, ?)",
                        (username, generate_password_hash(password)),
                    )
                    user_id = cursor.lastrowid
            except sqlite3.IntegrityError:
                error = "Username is already taken."
            else:
                session.clear()
                session["user_id"] = user_id
                flash("Account created successfully.", "success")
                return redirect(url_for("dashboard"))

        flash(error, "error")

    return render_template("login.html", mode="signup")


@app.route("/login", methods=["GET", "POST"])
def login():
    if g.user is not None:
        return redirect(url_for("dashboard"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        db = get_db()
        user_row = db.execute(
            "SELECT id, username, password_hash FROM users WHERE username = ?",
            (username,),
        ).fetchone()

        if user_row is None or not check_password_hash(
            user_row["password_hash"], password
        ):
            flash("Invalid username or password.", "error")
        else:
            session.clear()
            session["user_id"] = user_row["id"]
            flash("Logged in successfully.", "success")
            return redirect(url_for("dashboard"))

    return render_template("login.html", mode="login")


@app.route("/logout")
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("login"))


@app.route("/user")
@login_required
def user():
    return render_template("user.html", user=g.user)


@app.route("/dashboard")
@login_required
def dashboard():
    active_key = get_active_api_key(g.user["id"])
    masked_key = f"{active_key['key_prefix']}..." if active_key else None
    keys = get_user_api_keys(g.user["id"])
    return render_template(
        "dashboard.html",
        user=g.user,
        api_key=masked_key,
        active_key=active_key,
        keys=keys,
        newly_generated=False,
    )


@app.route("/api-key/generate", methods=["POST"])
@login_required
def generate_api_key():
    key_label = request.form.get("key_label", "").strip()
    if len(key_label) > MAX_LABEL_LENGTH:
        flash(f"Key label must be {MAX_LABEL_LENGTH} characters or fewer.", "error")
        return redirect(url_for("dashboard"))

    created = create_api_key(g.user["id"], label=key_label or None)
    active_key = get_active_api_key(g.user["id"])
    keys = get_user_api_keys(g.user["id"])

    return render_template(
        "dashboard.html",
        user=g.user,
        api_key=created["api_key"],
        active_key=active_key,
        keys=keys,
        newly_generated=True,
    )


if __name__ == "__main__":
    init_db()
    app.run()
