import functools
import hashlib
import hmac
import os
import re
import secrets
import sqlite3
from urllib.parse import urlparse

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

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
API_KEY_PREFIX = "sk_"
USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,50}$")
MAX_LABEL_LENGTH = 100
MIN_PASSWORD_LENGTH = 8

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
app.config["DATABASE"] = os.environ.get(
    "DATABASE_PATH", os.path.join(BASE_DIR, "app.db")
)
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["SESSION_COOKIE_SECURE"] = os.environ.get("FLASK_ENV") == "production"


def _connect_db(db_path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def get_db() -> sqlite3.Connection:
    if "db" not in g:
        g.db = _connect_db(app.config["DATABASE"])
    return g.db


@app.teardown_appcontext
def close_db(exception=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    conn = _connect_db(app.config["DATABASE"])
    try:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS api_keys (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                key_hash TEXT NOT NULL UNIQUE,
                key_prefix TEXT NOT NULL,
                label TEXT,
                is_active INTEGER NOT NULL DEFAULT 1,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_api_keys_user_id
                ON api_keys (user_id);
            """
        )
        conn.commit()
    finally:
        conn.close()


def generate_csrf_token() -> str:
    token = session.get("_csrf_token")
    if not token:
        token = secrets.token_hex(32)
        session["_csrf_token"] = token
    return token


@app.context_processor
def inject_template_globals():
    return {
        "csrf_token": generate_csrf_token,
        "current_user": get_current_user(),
    }


@app.before_request
def csrf_protect():
    if request.method in ("POST", "PUT", "PATCH", "DELETE"):
        session_token = session.get("_csrf_token")
        submitted_token = request.form.get("csrf_token") or request.headers.get(
            "X-CSRF-Token"
        )
        if (
            not session_token
            or not submitted_token
            or not hmac.compare_digest(session_token, submitted_token)
        ):
            abort(400, description="Invalid or missing CSRF token.")


def get_current_user():
    user_id = session.get("user_id")
    if user_id is None:
        return None
    db = get_db()
    user = db.execute(
        "SELECT id, username, created_at FROM users WHERE id = ?",
        (user_id,),
    ).fetchone()
    if user is None:
        session.pop("user_id", None)
    return user


def login_required(view):
    @functools.wraps(view)
    def wrapped_view(*args, **kwargs):
        if get_current_user() is None:
            flash("Please log in to access this page.", "error")
            return redirect(url_for("login", next=request.path))
        return view(*args, **kwargs)

    return wrapped_view


def _is_safe_redirect(target: str | None) -> bool:
    if not target:
        return False
    parsed = urlparse(target)
    return not parsed.scheme and not parsed.netloc and target.startswith("/")


def hash_api_key(raw_key: str) -> str:
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()


def create_api_key(
    user_id: int,
    label: str | None = None,
    deactivate_existing: bool = True,
) -> dict:
    """Generate a cryptographically secure API key and store its hash in the database.

    Returns a dictionary containing the plaintext key (returned only once) and
    key metadata. Only the SHA-256 hash and non-sensitive prefix are persisted.
    """
    cleaned_label = label.strip() if label else None
    if cleaned_label == "":
        cleaned_label = None
    if cleaned_label and len(cleaned_label) > MAX_LABEL_LENGTH:
        raise ValueError(f"Key label must be at most {MAX_LABEL_LENGTH} characters.")

    raw_key = f"{API_KEY_PREFIX}{secrets.token_urlsafe(32)}"
    key_hash = hash_api_key(raw_key)
    key_prefix = raw_key[:11]

    db = get_db()
    if deactivate_existing:
        db.execute(
            "UPDATE api_keys SET is_active = 0 WHERE user_id = ? AND is_active = 1",
            (user_id,),
        )

    cursor = db.execute(
        """
        INSERT INTO api_keys (user_id, key_hash, key_prefix, label, is_active)
        VALUES (?, ?, ?, ?, 1)
        """,
        (user_id, key_hash, key_prefix, cleaned_label),
    )
    db.commit()

    return {
        "id": cursor.lastrowid,
        "api_key": raw_key,
        "key_prefix": key_prefix,
        "label": cleaned_label,
        "is_active": True,
    }


def verify_api_key(raw_key: str):
    """Verify a raw API key against stored active key hashes."""
    if not raw_key or not raw_key.startswith(API_KEY_PREFIX):
        return None
    key_hash = hash_api_key(raw_key)
    db = get_db()
    row = db.execute(
        """
        SELECT ak.id, ak.user_id, ak.key_hash, ak.key_prefix, ak.label,
               ak.is_active, ak.created_at, u.username
        FROM api_keys ak
        JOIN users u ON u.id = ak.user_id
        WHERE ak.key_hash = ? AND ak.is_active = 1
        """,
        (key_hash,),
    ).fetchone()
    if row is None or not hmac.compare_digest(row["key_hash"], key_hash):
        return None
    return row


def revoke_api_key(user_id: int, key_id: int) -> bool:
    db = get_db()
    cursor = db.execute(
        "UPDATE api_keys SET is_active = 0 WHERE id = ? AND user_id = ? AND is_active = 1",
        (key_id, user_id),
    )
    db.commit()
    return cursor.rowcount > 0


def get_user_api_keys(user_id: int):
    db = get_db()
    return db.execute(
        """
        SELECT id, key_prefix, label, is_active, created_at
        FROM api_keys
        WHERE user_id = ?
        ORDER BY created_at DESC, id DESC
        """,
        (user_id,),
    ).fetchall()


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/signup", methods=["GET", "POST"])
def signup():
    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""

        if not USERNAME_RE.match(username):
            flash(
                "Username must be 3-50 characters and contain only letters, numbers, '.', '_', or '-'.",
                "error",
            )
            return render_template("login.html", mode="signup"), 400

        if len(password) < MIN_PASSWORD_LENGTH:
            flash(
                f"Password must be at least {MIN_PASSWORD_LENGTH} characters long.",
                "error",
            )
            return render_template("login.html", mode="signup"), 400

        db = get_db()
        try:
            cursor = db.execute(
                "INSERT INTO users (username, password_hash) VALUES (?, ?)",
                (username, generate_password_hash(password)),
            )
            db.commit()
        except sqlite3.IntegrityError:
            flash("An account with that username already exists.", "error")
            return render_template("login.html", mode="signup"), 409

        session.clear()
        session["user_id"] = cursor.lastrowid
        generate_csrf_token()
        flash("Account created successfully.", "success")
        return redirect(url_for("dashboard"))

    return render_template("login.html", mode="signup")


@app.route("/login", methods=["POST", "GET"])
def login():
    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""

        db = get_db()
        user = db.execute(
            "SELECT id, username, password_hash FROM users WHERE username = ?",
            (username,),
        ).fetchone()

        if user is None or not check_password_hash(user["password_hash"], password):
            flash("Invalid username or password.", "error")
            return render_template("login.html", mode="login"), 401

        session.clear()
        session["user_id"] = user["id"]
        generate_csrf_token()

        next_url = request.args.get("next") or request.form.get("next")
        if _is_safe_redirect(next_url):
            return redirect(next_url)
        return redirect(url_for("dashboard"))

    return render_template("login.html", mode="login")


@app.route("/logout", methods=["POST"])
@login_required
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("index"))


@app.route("/user")
@login_required
def user():
    return render_template("user.html")


@app.route("/dashboard")
@login_required
def dashboard():
    current_user = get_current_user()
    newly_generated_key = session.pop("newly_generated_key", None)
    keys = get_user_api_keys(current_user["id"])
    active_key = next((k for k in keys if k["is_active"]), None)

    display_key = newly_generated_key
    if display_key is None and active_key is not None:
        display_key = f"{active_key['key_prefix']}..."

    return render_template(
        "dashboard.html",
        api_key=display_key,
        is_new_key=newly_generated_key is not None,
        active_key=active_key,
        api_keys=keys,
    )


@app.route("/api-key/generate", methods=["POST"])
@login_required
def generate_api_key():
    current_user = get_current_user()
    key_label = request.form.get("key_label")

    try:
        result = create_api_key(
            user_id=current_user["id"],
            label=key_label,
            deactivate_existing=True,
        )
    except ValueError as exc:
        flash(str(exc), "error")
        return redirect(url_for("dashboard"))

    session["newly_generated_key"] = result["api_key"]
    flash(
        "New API key generated. Copy it now — for security, it will not be shown again.",
        "success",
    )
    return redirect(url_for("dashboard"))


@app.route("/api-key/<int:key_id>/revoke", methods=["POST"])
@login_required
def revoke_api_key_route(key_id: int):
    current_user = get_current_user()
    if revoke_api_key(current_user["id"], key_id):
        flash("API key revoked.", "success")
    else:
        flash("API key not found or already revoked.", "error")
    return redirect(url_for("dashboard"))


if __name__ == "__main__":
    init_db()
    app.run()
