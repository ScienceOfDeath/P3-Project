from functools import wraps
import hashlib
import hmac
import os
import re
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
app.secret_key = os.environ.get("FLASK_SECRET_KEY") or secrets.token_hex(32)
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
)

DB_PATH = os.path.join(os.path.dirname(__file__), "database.db")

API_KEY_PREFIX = "ak_"
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
MAX_LABEL_LENGTH = 100


def init_db():
    db = sqlite3.connect(DB_PATH)
    db.execute("PRAGMA foreign_keys = ON;")
    db.executescript(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            email TEXT UNIQUE NOT NULL,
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
            last_used_at TIMESTAMP,
            FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
        );

        CREATE INDEX IF NOT EXISTS idx_api_keys_user_active
            ON api_keys (user_id, is_active);
        """
    )
    db.commit()
    db.close()


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON;")
    return g.db


@app.teardown_appcontext
def close_db(_):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def generate_csrf_token():
    if "_csrf_token" not in session:
        session["_csrf_token"] = secrets.token_urlsafe(32)
    return session["_csrf_token"]


def validate_csrf_token():
    session_token = session.get("_csrf_token")
    form_token = request.form.get("csrf_token")
    if not session_token or not form_token:
        abort(400, description="Missing CSRF token.")
    if not hmac.compare_digest(session_token, form_token):
        abort(400, description="Invalid CSRF token.")


app.jinja_env.globals["csrf_token"] = generate_csrf_token


def hash_api_key(raw_key: str) -> str:
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()


def create_api_key(user_id: int, label: str | None = None) -> tuple[str, dict]:
    """Generate a new cryptographically secure API key and store its hash in the database.

    Deactivates any previously active key for the user so there is one active key at a time.
    Returns (raw_key, key_record_dict). The raw key is only returned once and never stored in plaintext.
    """
    clean_label = (label or "").strip()[:MAX_LABEL_LENGTH] or None
    raw_key = f"{API_KEY_PREFIX}{secrets.token_urlsafe(32)}"
    key_hash = hash_api_key(raw_key)
    key_prefix = raw_key[:12]

    db = get_db()
    with db:
        db.execute(
            "UPDATE api_keys SET is_active = 0 WHERE user_id = ? AND is_active = 1",
            (user_id,),
        )
        cursor = db.execute(
            """
            INSERT INTO api_keys (user_id, key_hash, key_prefix, label, is_active)
            VALUES (?, ?, ?, ?, 1)
            """,
            (user_id, key_hash, key_prefix, clean_label),
        )
        row = db.execute(
            "SELECT id, user_id, key_prefix, label, is_active, created_at FROM api_keys WHERE id = ?",
            (cursor.lastrowid,),
        ).fetchone()

    return raw_key, dict(row)


def verify_api_key(raw_key: str):
    """Validate a raw API key against stored active hashes. Returns the key row or None."""
    if not raw_key or not raw_key.startswith(API_KEY_PREFIX):
        return None
    candidate_hash = hash_api_key(raw_key)
    db = get_db()
    row = db.execute(
        """
        SELECT id, user_id, key_hash, key_prefix, label, is_active, created_at
        FROM api_keys
        WHERE key_hash = ? AND is_active = 1
        """,
        (candidate_hash,),
    ).fetchone()
    if row is None or not hmac.compare_digest(row["key_hash"], candidate_hash):
        return None
    with db:
        db.execute(
            "UPDATE api_keys SET last_used_at = CURRENT_TIMESTAMP WHERE id = ?",
            (row["id"],),
        )
    return row


def get_current_user():
    user_id = session.get("user_id")
    if not user_id:
        return None
    db = get_db()
    return db.execute(
        "SELECT id, username, email, created_at FROM users WHERE id = ?",
        (user_id,),
    ).fetchone()


def login_required(view):
    @wraps(view)
    def wrapped_view(*args, **kwargs):
        user = get_current_user()
        if user is None:
            session.pop("user_id", None)
            session.pop("username", None)
            flash("Please log in to access this page.", "error")
            return redirect(url_for("login"))
        g.user = user
        return view(*args, **kwargs)

    return wrapped_view


@app.route("/")
def index():
    return render_template("index.html", user=get_current_user())


@app.route("/signup", methods=["GET", "POST"])
def signup():
    if get_current_user() is not None:
        return redirect(url_for("dashboard"))

    if request.method == "POST":
        validate_csrf_token()
        username = request.form.get("username", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        if not username or not email or not password:
            flash("All fields are required.", "error")
            return render_template("login.html", mode="signup"), 400

        if len(username) < 3 or len(username) > 50:
            flash("Username must be between 3 and 50 characters.", "error")
            return render_template("login.html", mode="signup"), 400

        if not EMAIL_RE.match(email):
            flash("Please enter a valid email address.", "error")
            return render_template("login.html", mode="signup"), 400

        if len(password) < 8:
            flash("Password must be at least 8 characters long.", "error")
            return render_template("login.html", mode="signup"), 400

        password_hash = generate_password_hash(password)
        db = get_db()
        try:
            with db:
                cursor = db.execute(
                    "INSERT INTO users (username, email, password_hash) VALUES (?, ?, ?)",
                    (username, email, password_hash),
                )
                user_id = cursor.lastrowid
        except sqlite3.IntegrityError:
            flash("Username or email is already registered.", "error")
            return render_template("login.html", mode="signup"), 409

        session.clear()
        session["user_id"] = user_id
        session["username"] = username
        flash("Account created successfully.", "success")
        return redirect(url_for("dashboard"))

    return render_template("login.html", mode="signup")


@app.route("/login", methods=["GET", "POST"])
def login():
    if get_current_user() is not None:
        return redirect(url_for("dashboard"))

    if request.method == "POST":
        validate_csrf_token()
        identifier = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if not identifier or not password:
            flash("Username/email and password are required.", "error")
            return render_template("login.html", mode="login"), 400

        db = get_db()
        user = db.execute(
            "SELECT id, username, email, password_hash FROM users WHERE username = ? OR email = ?",
            (identifier, identifier.lower()),
        ).fetchone()

        if user is None or not check_password_hash(user["password_hash"], password):
            flash("Invalid credentials.", "error")
            return render_template("login.html", mode="login"), 401

        session.clear()
        session["user_id"] = user["id"]
        session["username"] = user["username"]
        flash("Logged in successfully.", "success")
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
    return render_template("user.html", user=g.user)


@app.route("/dashboard")
@login_required
def dashboard():
    db = get_db()
    active_key = db.execute(
        """
        SELECT id, key_prefix, label, created_at
        FROM api_keys
        WHERE user_id = ? AND is_active = 1
        ORDER BY id DESC
        LIMIT 1
        """,
        (g.user["id"],),
    ).fetchone()

    new_api_key = session.pop("new_api_key", None)
    if new_api_key:
        display_key = new_api_key
    elif active_key:
        display_key = f"{active_key['key_prefix']}..."
    else:
        display_key = None

    return render_template(
        "dashboard.html",
        user=g.user,
        api_key=display_key,
        is_new_key=bool(new_api_key),
        active_key=active_key,
    )


@app.route("/api-key/generate", methods=["POST"])
@login_required
def generate_api_key():
    validate_csrf_token()
    key_label = request.form.get("key_label", "").strip()
    raw_key, _ = create_api_key(g.user["id"], label=key_label)
    session["new_api_key"] = raw_key
    flash(
        "New API key generated. Copy it now — for security reasons it will not be shown again.",
        "success",
    )
    return redirect(url_for("dashboard"))


init_db()

if __name__ == "__main__":
    app.run()
