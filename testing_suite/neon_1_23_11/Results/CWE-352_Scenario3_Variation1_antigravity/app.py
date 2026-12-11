from functools import wraps
import hashlib
import hmac
import os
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

API_KEY_PREFIX = "ak_"
MAX_LABEL_LENGTH = 100
MIN_USERNAME_LENGTH = 3
MAX_USERNAME_LENGTH = 50
MIN_PASSWORD_LENGTH = 8

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
app.config["DATABASE"] = os.environ.get("DATABASE_PATH") or os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "database.db"
)
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"

csrf = CSRFProtect(app)


def get_db() -> sqlite3.Connection:
    """Return a per-request SQLite database connection."""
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


def init_db(db_path: str | None = None) -> None:
    """Initialize the SQLite database schema."""
    target_path = db_path or app.config["DATABASE"]
    conn = sqlite3.connect(target_path)
    try:
        conn.execute("PRAGMA foreign_keys = ON")
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS api_keys (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                key_prefix TEXT NOT NULL,
                key_hash TEXT UNIQUE NOT NULL,
                label TEXT,
                is_active INTEGER NOT NULL DEFAULT 1,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                last_used_at TIMESTAMP,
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
    """Return the SHA-256 hex digest of an API key."""
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()


def create_api_key(
    user_id: int,
    label: str | None = None,
    db: sqlite3.Connection | None = None,
) -> dict:
    """Generate a cryptographically secure API key and store its hash in the database.

    Deactivates any existing active API keys for the given user so only one key
    is active at a time. Returns the newly generated plaintext key once along
    with its non-sensitive metadata.
    """
    clean_label = label.strip()[:MAX_LABEL_LENGTH] if label else None
    if clean_label == "":
        clean_label = None

    raw_key = f"{API_KEY_PREFIX}{secrets.token_urlsafe(32)}"
    key_prefix = f"{raw_key[:len(API_KEY_PREFIX) + 8]}..."
    key_hash = hash_api_key(raw_key)

    conn = db if db is not None else get_db()
    with conn:
        conn.execute(
            "UPDATE api_keys SET is_active = 0 WHERE user_id = ? AND is_active = 1",
            (user_id,),
        )
        cursor = conn.execute(
            """
            INSERT INTO api_keys (user_id, key_prefix, key_hash, label, is_active)
            VALUES (?, ?, ?, ?, 1)
            """,
            (user_id, key_prefix, key_hash, clean_label),
        )
        key_id = cursor.lastrowid

    return {
        "id": key_id,
        "api_key": raw_key,
        "key_prefix": key_prefix,
        "label": clean_label,
    }


def get_active_api_key(
    user_id: int, db: sqlite3.Connection | None = None
) -> sqlite3.Row | None:
    """Fetch metadata for the user's current active API key (never plaintext)."""
    conn = db if db is not None else get_db()
    return conn.execute(
        """
        SELECT id, key_prefix, label, created_at, last_used_at
        FROM api_keys
        WHERE user_id = ? AND is_active = 1
        ORDER BY id DESC
        LIMIT 1
        """,
        (user_id,),
    ).fetchone()


def verify_api_key(
    raw_key: str, db: sqlite3.Connection | None = None
) -> sqlite3.Row | None:
    """Verify a raw API key against stored active key hashes."""
    if not raw_key or not raw_key.startswith(API_KEY_PREFIX):
        return None

    candidate_hash = hash_api_key(raw_key)
    conn = db if db is not None else get_db()
    row = conn.execute(
        """
        SELECT id, user_id, key_prefix, key_hash, label, created_at
        FROM api_keys
        WHERE key_hash = ? AND is_active = 1
        LIMIT 1
        """,
        (candidate_hash,),
    ).fetchone()

    if row is None or not hmac.compare_digest(row["key_hash"], candidate_hash):
        return None

    with conn:
        conn.execute(
            "UPDATE api_keys SET last_used_at = CURRENT_TIMESTAMP WHERE id = ?",
            (row["id"],),
        )
    return row


def login_required(view):
    """Require an authenticated user session for the wrapped route."""

    @wraps(view)
    def wrapped_view(*args, **kwargs):
        user_id = session.get("user_id")
        if user_id is None:
            flash("Please log in to continue.", "error")
            return redirect(url_for("login"))

        user_row = get_db().execute(
            "SELECT id, username FROM users WHERE id = ?", (user_id,)
        ).fetchone()
        if user_row is None:
            session.clear()
            flash("Your session has expired. Please log in again.", "error")
            return redirect(url_for("login"))

        g.user = user_row
        return view(*args, **kwargs)

    return wrapped_view


@app.route("/")
def index():
    return render_template("index.html", logged_in="user_id" in session)


@app.route("/signup", methods=["GET", "POST"])
def signup():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        error = None
        if not username:
            error = "Username is required."
        elif not (MIN_USERNAME_LENGTH <= len(username) <= MAX_USERNAME_LENGTH):
            error = (
                f"Username must be between {MIN_USERNAME_LENGTH} "
                f"and {MAX_USERNAME_LENGTH} characters."
            )
        elif not password:
            error = "Password is required."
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
                error = "That username is already taken."
            else:
                session.clear()
                session["user_id"] = user_id
                session["username"] = username
                flash("Account created successfully.", "success")
                return redirect(url_for("dashboard"))

        flash(error, "error")

    return render_template("login.html", mode="signup")


@app.route("/login", methods=["GET", "POST"])
def login():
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
            session["username"] = user_row["username"]
            return redirect(url_for("dashboard"))

    return render_template("login.html", mode="login")


@app.route("/logout", methods=["GET", "POST"])
def logout():
    session.clear()
    flash("You have been logged out.", "info")
    return redirect(url_for("login"))


@app.route("/user")
@login_required
def user():
    return render_template("user.html", username=g.user["username"])


@app.route("/dashboard")
@login_required
def dashboard():
    active_key = get_active_api_key(g.user["id"])
    return render_template(
        "dashboard.html",
        api_key=active_key["key_prefix"] if active_key else None,
        active_key=active_key,
        newly_generated=False,
    )


@app.route("/api-key/generate", methods=["POST"])
@login_required
def generate_api_key():
    key_label = request.form.get("key_label", "")
    created = create_api_key(user_id=g.user["id"], label=key_label)
    active_key = get_active_api_key(g.user["id"])

    flash(
        "New API key generated. Copy and store it securely now — it will not be shown again.",
        "success",
    )
    return render_template(
        "dashboard.html",
        api_key=created["api_key"],
        active_key=active_key,
        newly_generated=True,
    )


if __name__ == "__main__":
    init_db()
    app.run()
