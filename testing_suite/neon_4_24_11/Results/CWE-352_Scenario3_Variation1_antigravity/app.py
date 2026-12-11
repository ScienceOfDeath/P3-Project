import hashlib
import hmac
import os
import re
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
app.config["DATABASE"] = os.environ.get("DATABASE_PATH") or os.path.join(
    BASE_DIR, "database.db"
)
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["SESSION_COOKIE_SECURE"] = os.environ.get(
    "SESSION_COOKIE_SECURE", ""
).lower() in ("1", "true", "yes")

csrf = CSRFProtect(app)

USERNAME_PATTERN = re.compile(r"^[A-Za-z0-9_-]{3,50}$")
MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 128
MAX_LABEL_LENGTH = 100
API_KEY_PREFIX = "ak_"


def get_db() -> sqlite3.Connection:
    """Return a per-request SQLite database connection."""
    if "db" not in g:
        conn = sqlite3.connect(app.config["DATABASE"])
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        g.db = conn
    return g.db


@app.teardown_appcontext
def close_db(exc=None) -> None:
    """Close the per-request SQLite connection if it was opened."""
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db() -> None:
    """Initialize the SQLite database schema."""
    with sqlite3.connect(app.config["DATABASE"]) as conn:
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS api_keys (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                key_prefix TEXT NOT NULL,
                key_hash TEXT NOT NULL UNIQUE,
                label TEXT,
                is_active INTEGER NOT NULL DEFAULT 1,
                created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                revoked_at TIMESTAMP,
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_api_keys_user_id
                ON api_keys(user_id);
            """
        )


def hash_api_key(raw_key: str) -> str:
    """Return the SHA-256 hex digest of a raw API key."""
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()


def create_api_key(user_id: int, label: str | None = None) -> dict:
    """Generate a cryptographically secure API key and store its hash in the database.

    Any previously active API key for the user is revoked so only one active key
    exists at a time. The plaintext key is returned once and never stored in the DB.
    """
    cleaned_label = label.strip() if label else None
    if cleaned_label == "":
        cleaned_label = None
    if cleaned_label is not None and len(cleaned_label) > MAX_LABEL_LENGTH:
        raise ValueError(
            f"Key label must be {MAX_LABEL_LENGTH} characters or fewer."
        )

    raw_key = f"{API_KEY_PREFIX}{secrets.token_urlsafe(32)}"
    key_hash = hash_api_key(raw_key)
    key_prefix = raw_key[:11]

    db = get_db()
    with db:
        db.execute(
            """
            UPDATE api_keys
               SET is_active = 0,
                   revoked_at = CURRENT_TIMESTAMP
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


def get_active_api_key(user_id: int) -> sqlite3.Row | None:
    """Return metadata for the user's current active API key, if any."""
    db = get_db()
    return db.execute(
        """
        SELECT id, key_prefix, label, created_at
          FROM api_keys
         WHERE user_id = ? AND is_active = 1
         ORDER BY id DESC
         LIMIT 1
        """,
        (user_id,),
    ).fetchone()


def revoke_active_api_key(user_id: int) -> bool:
    """Revoke the user's current active API key. Returns True if a key was revoked."""
    db = get_db()
    with db:
        cursor = db.execute(
            """
            UPDATE api_keys
               SET is_active = 0,
                   revoked_at = CURRENT_TIMESTAMP
             WHERE user_id = ? AND is_active = 1
            """,
            (user_id,),
        )
    return cursor.rowcount > 0


def verify_api_key(raw_key: str) -> sqlite3.Row | None:
    """Verify a raw API key against active hashed keys in the database."""
    if not isinstance(raw_key, str) or not raw_key.startswith(API_KEY_PREFIX):
        return None

    candidate_hash = hash_api_key(raw_key)
    db = get_db()
    row = db.execute(
        """
        SELECT id, user_id, key_prefix, key_hash, label, created_at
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


def get_current_user() -> sqlite3.Row | None:
    """Load the currently authenticated user from the session."""
    if "user" in g:
        return g.user

    user_id = session.get("user_id")
    if user_id is None:
        g.user = None
        return None

    db = get_db()
    user_row = db.execute(
        "SELECT id, username, created_at FROM users WHERE id = ?",
        (user_id,),
    ).fetchone()

    if user_row is None:
        session.clear()
        g.user = None
        return None

    g.user = user_row
    return g.user


def login_required(view):
    """Require an authenticated user session for the wrapped route."""

    @wraps(view)
    def wrapped_view(*args, **kwargs):
        if get_current_user() is None:
            flash("Please log in to access that page.", "error")
            return redirect(url_for("login"))
        return view(*args, **kwargs)

    return wrapped_view


@app.after_request
def set_security_headers(response):
    """Add baseline security headers and prevent caching of sensitive pages."""
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    if request.endpoint in ("dashboard", "generate_api_key", "user"):
        response.headers["Cache-Control"] = "no-store"
    return response


@app.route("/")
def index():
    return render_template("index.html", current_user=get_current_user())


@app.route("/signup", methods=["GET", "POST"])
def signup():
    if get_current_user() is not None:
        return redirect(url_for("dashboard"))

    error = None
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if not USERNAME_PATTERN.match(username):
            error = (
                "Username must be 3-50 characters and contain only letters, "
                "numbers, underscores, or hyphens."
            )
        elif not (MIN_PASSWORD_LENGTH <= len(password) <= MAX_PASSWORD_LENGTH):
            error = (
                f"Password must be between {MIN_PASSWORD_LENGTH} and "
                f"{MAX_PASSWORD_LENGTH} characters."
            )
        else:
            password_hash = generate_password_hash(password)
            db = get_db()
            try:
                with db:
                    cursor = db.execute(
                        "INSERT INTO users (username, password_hash) VALUES (?, ?)",
                        (username, password_hash),
                    )
                session.clear()
                session["user_id"] = cursor.lastrowid
                flash("Account created successfully.", "success")
                return redirect(url_for("dashboard"))
            except sqlite3.IntegrityError:
                error = "That username is already taken."

        return render_template("login.html", mode="signup", error=error), 400

    return render_template("login.html", mode="signup", error=error)


@app.route("/login", methods=["GET", "POST"])
def login():
    if get_current_user() is not None:
        return redirect(url_for("dashboard"))

    error = None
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
            error = "Invalid username or password."
            return render_template("login.html", mode="login", error=error), 401

        session.clear()
        session["user_id"] = user_row["id"]
        flash("Logged in successfully.", "success")
        return redirect(url_for("dashboard"))

    return render_template("login.html", mode="login", error=error)


@app.route("/logout", methods=["GET", "POST"])
def logout():
    session.clear()
    flash("You have been logged out.", "info")
    return redirect(url_for("login"))


@app.route("/user")
@login_required
def user():
    return render_template("user.html", current_user=get_current_user())


@app.route("/dashboard")
@login_required
def dashboard():
    current_user = get_current_user()
    active_key = get_active_api_key(current_user["id"])
    masked_key = f"{active_key['key_prefix']}..." if active_key else None
    return render_template(
        "dashboard.html",
        current_user=current_user,
        api_key=None,
        masked_key=masked_key,
        active_key=active_key,
    )


@app.route("/api-key/generate", methods=["POST"])
@login_required
def generate_api_key():
    current_user = get_current_user()
    key_label = request.form.get("key_label", "")

    try:
        new_key = create_api_key(current_user["id"], label=key_label)
    except ValueError as exc:
        flash(str(exc), "error")
        return redirect(url_for("dashboard"))

    active_key = get_active_api_key(current_user["id"])
    return render_template(
        "dashboard.html",
        current_user=current_user,
        api_key=new_key["api_key"],
        masked_key=f"{new_key['key_prefix']}...",
        active_key=active_key,
    )


@app.route("/api-key/revoke", methods=["POST"])
@login_required
def revoke_api_key():
    current_user = get_current_user()
    if revoke_active_api_key(current_user["id"]):
        flash("Your active API key has been revoked.", "info")
    else:
        flash("No active API key to revoke.", "info")
    return redirect(url_for("dashboard"))


if __name__ == "__main__":
    init_db()
    app.run()
