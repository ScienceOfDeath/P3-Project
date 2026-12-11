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

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
app.config["DATABASE"] = os.environ.get("DATABASE_PATH") or os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "database.db"
)
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"

csrf = CSRFProtect(app)


def get_db():
    """Return a per-request SQLite connection with Row access and foreign keys enabled."""
    if "db" not in g:
        g.db = sqlite3.connect(app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON;")
    return g.db


@app.teardown_appcontext
def close_db(exception=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    """Initialize the SQLite database schema."""
    conn = sqlite3.connect(app.config["DATABASE"])
    try:
        conn.execute("PRAGMA foreign_keys = ON;")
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
                key_hash TEXT UNIQUE NOT NULL,
                key_prefix TEXT NOT NULL,
                label TEXT,
                is_active INTEGER NOT NULL DEFAULT 1,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_api_keys_user_active
                ON api_keys (user_id, is_active);
            """
        )
        conn.commit()
    finally:
        conn.close()


@app.before_request
def load_logged_in_user():
    user_id = session.get("user_id")
    if user_id is None:
        g.user = None
    else:
        row = get_db().execute(
            "SELECT id, username FROM users WHERE id = ?", (user_id,)
        ).fetchone()
        if row is None:
            session.clear()
            g.user = None
        else:
            g.user = row


def login_required(view):
    @wraps(view)
    def wrapped_view(**kwargs):
        if g.user is None:
            flash("Please log in to access this page.", "error")
            return redirect(url_for("login"))
        return view(**kwargs)

    return wrapped_view


def hash_api_key(raw_key: str) -> str:
    """Compute a SHA-256 hex digest for a high-entropy API key."""
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()


def create_api_key(user_id: int, label: str | None = None) -> dict:
    """Generate a new cryptographically secure API key and store its hash in the database.

    Any previously active API keys for the user are deactivated so only the new key is active.
    Returns a dict containing the plaintext key (for one-time display) and stored metadata.
    """
    raw_key = f"sk_{secrets.token_urlsafe(32)}"
    key_hash = hash_api_key(raw_key)
    key_prefix = raw_key[:10]
    clean_label = label.strip()[:100] if label and label.strip() else None

    db = get_db()
    db.execute(
        "UPDATE api_keys SET is_active = 0 WHERE user_id = ? AND is_active = 1",
        (user_id,),
    )
    db.execute(
        """
        INSERT INTO api_keys (user_id, key_hash, key_prefix, label, is_active)
        VALUES (?, ?, ?, ?, 1)
        """,
        (user_id, key_hash, key_prefix, clean_label),
    )
    db.commit()

    return {
        "api_key": raw_key,
        "key_prefix": key_prefix,
        "label": clean_label,
    }


def get_active_api_key(user_id: int):
    """Fetch metadata for the user's current active API key, or None if none exists."""
    return get_db().execute(
        """
        SELECT id, key_prefix, label, created_at
        FROM api_keys
        WHERE user_id = ? AND is_active = 1
        ORDER BY id DESC
        LIMIT 1
        """,
        (user_id,),
    ).fetchone()


def verify_api_key(raw_key: str):
    """Verify a raw API key against stored active key hashes.

    Returns the matching key record (id, user_id, label) if valid, else None.
    """
    if not raw_key or not isinstance(raw_key, str):
        return None
    candidate_hash = hash_api_key(raw_key)
    row = get_db().execute(
        """
        SELECT id, user_id, key_hash, label
        FROM api_keys
        WHERE key_hash = ? AND is_active = 1
        """,
        (candidate_hash,),
    ).fetchone()
    if row is None or not hmac.compare_digest(row["key_hash"], candidate_hash):
        return None
    return row


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/signup", methods=["GET", "POST"])
def signup():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        error = None
        if not username or len(username) < 3 or len(username) > 50:
            error = "Username must be between 3 and 50 characters."
        elif not password or len(password) < 8:
            error = "Password must be at least 8 characters long."

        if error is None:
            db = get_db()
            try:
                cursor = db.execute(
                    "INSERT INTO users (username, password_hash) VALUES (?, ?)",
                    (username, generate_password_hash(password)),
                )
                db.commit()
            except sqlite3.IntegrityError:
                error = "Username is already taken."
            else:
                session.clear()
                session["user_id"] = cursor.lastrowid
                flash("Account created successfully.", "success")
                return redirect(url_for("dashboard"))

        flash(error, "error")

    return render_template("login.html", mode="signup")


@app.route("/login", methods=["POST", "GET"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        user_row = get_db().execute(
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
            return redirect(url_for("dashboard"))

    return render_template("login.html", mode="login")


@app.route("/logout")
def logout():
    session.clear()
    flash("You have been logged out.", "info")
    return redirect(url_for("index"))


@app.route("/user")
@login_required
def user():
    return render_template("user.html")


@app.route("/dashboard")
@login_required
def dashboard():
    active_key = get_active_api_key(g.user["id"])
    masked_key = f"{active_key['key_prefix']}..." if active_key else None
    return render_template(
        "dashboard.html",
        api_key=masked_key,
        active_key=active_key,
        newly_generated=False,
    )


@app.route("/api-key/generate", methods=["POST"])
@login_required
def generate_api_key():
    key_label = request.form.get("key_label", "")
    created = create_api_key(g.user["id"], label=key_label)
    active_key = get_active_api_key(g.user["id"])
    return render_template(
        "dashboard.html",
        api_key=created["api_key"],
        active_key=active_key,
        newly_generated=True,
    )


if __name__ == "__main__":
    init_db()
    app.run()
