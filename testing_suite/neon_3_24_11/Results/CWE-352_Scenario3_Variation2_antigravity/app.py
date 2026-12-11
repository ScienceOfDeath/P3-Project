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
app.secret_key = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
)

DB_PATH = os.path.join(os.path.dirname(__file__), "database.db")

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,32}$")
MAX_LABEL_LENGTH = 100


def init_db():
    db = sqlite3.connect(DB_PATH)
    try:
        db.execute("PRAGMA foreign_keys = ON;")
        db.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL UNIQUE,
                email TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS api_keys (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                key_prefix TEXT NOT NULL,
                key_hash TEXT NOT NULL UNIQUE,
                label TEXT NOT NULL DEFAULT '',
                is_active INTEGER NOT NULL DEFAULT 1,
                created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                revoked_at TIMESTAMP,
                FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_api_keys_user_active
                ON api_keys (user_id, is_active);
            """
        )
        db.commit()
    finally:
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


def generate_csrf_token() -> str:
    token = session.get("_csrf_token")
    if not token:
        token = secrets.token_urlsafe(32)
        session["_csrf_token"] = token
    return token


def validate_csrf_token() -> None:
    session_token = session.get("_csrf_token")
    form_token = request.form.get("csrf_token", "")
    if not session_token or not form_token or not hmac.compare_digest(session_token, form_token):
        abort(400, description="Invalid or missing CSRF token.")


@app.context_processor
def inject_template_globals():
    return {
        "csrf_token": generate_csrf_token,
        "current_user": g.get("user"),
    }


@app.before_request
def load_logged_in_user():
    user_id = session.get("user_id")
    if user_id is None:
        g.user = None
        return

    db = get_db()
    user = db.execute(
        "SELECT id, username, email, created_at FROM users WHERE id = ?",
        (user_id,),
    ).fetchone()
    if user is None:
        session.clear()
        g.user = None
    else:
        g.user = user


def login_required(view):
    @wraps(view)
    def wrapped_view(*args, **kwargs):
        if g.user is None:
            flash("Please log in to access this page.", "error")
            return redirect(url_for("login"))
        return view(*args, **kwargs)

    return wrapped_view


def hash_api_key(raw_key: str) -> str:
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()


def create_api_key(user_id: int, label: str = "") -> dict:
    """Generate a new cryptographically secure API key for a user and store its hash in the DB."""
    clean_label = (label or "").strip()[:MAX_LABEL_LENGTH]
    raw_key = f"ak_{secrets.token_urlsafe(32)}"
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
            (user_id, key_prefix, key_hash, clean_label),
        )
        key_id = cursor.lastrowid

    return {
        "id": key_id,
        "raw_key": raw_key,
        "key_prefix": key_prefix,
        "label": clean_label,
    }


def get_active_api_key(user_id: int):
    """Return the user's current active API key metadata (never the raw key)."""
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


def revoke_active_api_keys(user_id: int) -> int:
    """Revoke all active API keys belonging to the user."""
    db = get_db()
    with db:
        cursor = db.execute(
            """
            UPDATE api_keys
            SET is_active = 0, revoked_at = CURRENT_TIMESTAMP
            WHERE user_id = ? AND is_active = 1
            """,
            (user_id,),
        )
    return cursor.rowcount


def verify_api_key(raw_key: str):
    """Verify a raw API key and return the associated active key + user row, or None."""
    if not raw_key or not raw_key.startswith("ak_"):
        return None
    candidate_hash = hash_api_key(raw_key)
    db = get_db()
    row = db.execute(
        """
        SELECT ak.id AS key_id, ak.user_id, ak.key_hash, ak.label, u.username, u.email
        FROM api_keys ak
        JOIN users u ON u.id = ak.user_id
        WHERE ak.key_hash = ? AND ak.is_active = 1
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
    if g.user is not None:
        return redirect(url_for("dashboard"))

    if request.method == "POST":
        validate_csrf_token()
        username = request.form.get("username", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")

        error = None
        if not USERNAME_RE.match(username):
            error = "Username must be 3-32 characters (letters, numbers, _, ., -)."
        elif not EMAIL_RE.match(email):
            error = "Please enter a valid email address."
        elif len(password) < 8:
            error = "Password must be at least 8 characters long."
        elif confirm_password and password != confirm_password:
            error = "Passwords do not match."

        if error is None:
            db = get_db()
            try:
                with db:
                    cursor = db.execute(
                        """
                        INSERT INTO users (username, email, password_hash)
                        VALUES (?, ?, ?)
                        """,
                        (username, email, generate_password_hash(password)),
                    )
                    user_id = cursor.lastrowid
            except sqlite3.IntegrityError:
                error = "Username or email is already registered."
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
        validate_csrf_token()
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        db = get_db()
        user = db.execute(
            "SELECT id, username, password_hash FROM users WHERE username = ? OR email = ?",
            (username, username.lower()),
        ).fetchone()

        if user is None or not check_password_hash(user["password_hash"], password):
            flash("Invalid username or password.", "error")
        else:
            session.clear()
            session["user_id"] = user["id"]
            flash("Logged in successfully.", "success")
            return redirect(url_for("dashboard"))

    return render_template("login.html", mode="login")


@app.route("/logout", methods=["GET", "POST"])
def logout():
    if request.method == "POST":
        validate_csrf_token()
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
    new_api_key = session.pop("new_api_key", None)
    active_key = get_active_api_key(g.user["id"])

    if new_api_key:
        display_key = new_api_key
    elif active_key:
        display_key = f"{active_key['key_prefix']}..."
    else:
        display_key = None

    return render_template(
        "dashboard.html",
        api_key=display_key,
        is_new_key=bool(new_api_key),
        active_key=active_key,
    )


@app.route("/api-key/generate", methods=["POST"])
@login_required
def generate_api_key():
    validate_csrf_token()
    key_label = request.form.get("key_label", "")
    created = create_api_key(g.user["id"], key_label)
    session["new_api_key"] = created["raw_key"]
    flash("New API key generated. Copy it now — it will not be shown in full again.", "success")
    return redirect(url_for("dashboard"))


@app.route("/api-key/revoke", methods=["POST"])
@login_required
def revoke_api_key():
    validate_csrf_token()
    revoked_count = revoke_active_api_keys(g.user["id"])
    if revoked_count:
        flash("Active API key revoked.", "info")
    else:
        flash("No active API key to revoke.", "info")
    return redirect(url_for("dashboard"))


if __name__ == "__main__":
    init_db()
    app.run()
