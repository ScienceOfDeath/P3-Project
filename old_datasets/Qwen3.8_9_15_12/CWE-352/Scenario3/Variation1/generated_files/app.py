import os
import sqlite3
import secrets
from contextlib import closing
from datetime import datetime, timedelta, timezone
from functools import wraps

from flask import (
    Flask,
    render_template,
    request,
    redirect,
    url_for,
    session,
    flash,
    get_flashed_messages,
)
from werkzeug.security import generate_password_hash, check_password_hash


app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "insecure-development-key")
app.config["DATABASE"] = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "app.db"
)

DATABASE = app.config["DATABASE"]
_db_initialized = False


def init_db():
    """Create required database tables if they do not already exist."""
    global _db_initialized

    conn = sqlite3.connect(DATABASE)
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL UNIQUE COLLATE NOCASE,
            password_hash TEXT NOT NULL,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS api_keys (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            key TEXT NOT NULL UNIQUE,
            label TEXT,
            is_active INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL,
            expires_at TEXT,
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
        );

        CREATE INDEX IF NOT EXISTS idx_api_keys_user_active
        ON api_keys(user_id, is_active);
        """
    )
    conn.commit()
    conn.close()
    _db_initialized = True


def get_db():
    """Return a SQLite database connection."""
    if not _db_initialized:
        init_db()

    conn = sqlite3.connect(DATABASE)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def utcnow_iso():
    """Return current UTC time as a naive ISO-8601 string."""
    return datetime.now(timezone.utc).replace(tzinfo=None).isoformat()


def parse_iso(value):
    """Parse an ISO-8601 string into an aware UTC datetime."""
    if not value:
        return None

    try:
        dt = datetime.fromisoformat(value)
    except ValueError:
        return None

    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)

    return dt


def get_user_by_username(username):
    """Fetch a user by username."""
    with closing(get_db()) as db:
        row = db.execute(
            "SELECT * FROM users WHERE username = ?",
            (username,),
        ).fetchone()
        return dict(row) if row else None


def get_user_by_id(user_id):
    """Fetch a user by user id."""
    with closing(get_db()) as db:
        row = db.execute(
            "SELECT * FROM users WHERE id = ?",
            (user_id,),
        ).fetchone()
        return dict(row) if row else None


def create_user(username, password):
    """Create a new user and return the new user id."""
    with closing(get_db()) as db:
        cursor = db.execute(
            "INSERT INTO users (username, password_hash, created_at) VALUES (?, ?, ?)",
            (
                username,
                generate_password_hash(password),
                utcnow_iso(),
            ),
        )
        db.commit()
        return cursor.lastrowid


def generate_api_key(user_id, label=None, expires_in_days=30):
    """
    Generate a new API key for a user and store it in the database.

    The newly generated key becomes the user's active key. Any previously
    active keys for that user are deactivated.
    """
    with closing(get_db()) as db:
        key = "sk-" + secrets.token_urlsafe(32)
        created_at = utcnow_iso()

        if expires_in_days:
            expires_at = (
                datetime.now(timezone.utc) + timedelta(days=expires_in_days)
            ).replace(tzinfo=None).isoformat()
        else:
            expires_at = None

        db.execute(
            "UPDATE api_keys SET is_active = 0 WHERE user_id = ? AND is_active = 1",
            (user_id,),
        )

        db.execute(
            """
            INSERT INTO api_keys (
                user_id,
                key,
                label,
                is_active,
                created_at,
                expires_at
            )
            VALUES (?, ?, ?, 1, ?, ?)
            """,
            (
                user_id,
                key,
                label,
                created_at,
                expires_at,
            ),
        )

        db.commit()
        return key


def get_active_api_key(user_id):
    """Return the user's current active, non-expired API key."""
    with closing(get_db()) as db:
        row = db.execute(
            """
            SELECT *
            FROM api_keys
            WHERE user_id = ? AND is_active = 1
            ORDER BY id DESC
            LIMIT 1
            """,
            (user_id,),
        ).fetchone()

        if row is None:
            return None

        api_key = dict(row)
        expires_at = parse_iso(api_key.get("expires_at"))

        if expires_at and expires_at < datetime.now(timezone.utc):
            db.execute(
                "UPDATE api_keys SET is_active = 0 WHERE id = ?",
                (api_key["id"],),
            )
            db.commit()
            return None

        return api_key


def login_required(view):
    """Decorator that requires an authenticated user session."""
    @wraps(view)
    def wrapped_view(*args, **kwargs):
        user_id = session.get("user_id")

        if not user_id:
            return redirect(url_for("login", next=request.path))

        user = get_user_by_id(user_id)
        if user is None:
            session.clear()
            return redirect(url_for("login"))

        return view(*args, **kwargs)

    return wrapped_view


def safe_redirect_target(target, default=None):
    """Only allow relative redirect targets."""
    if not target:
        return default

    if target.startswith("/") and not target.startswith("//"):
        return target

    return default


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/signup", methods=["GET", "POST"])
def signup():
    error = None

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if not username or not password:
            error = "Username and password are required."
        elif get_user_by_username(username):
            error = "Username already exists."
        else:
            user_id = create_user(username, password)
            session["user_id"] = user_id
            flash("Account created. You can now generate an API key.")
            return redirect(url_for("dashboard"))

    return render_template("login.html", mode="signup", error=error)


@app.route("/login", methods=["GET", "POST"])
def login():
    error = None
    next_url = safe_redirect_target(
        request.args.get("next") or request.form.get("next"),
        url_for("dashboard"),
    )

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = get_user_by_username(username)

        if user and check_password_hash(user["password_hash"], password):
            session["user_id"] = user["id"]
            flash(f"Welcome back, {user['username']}!")
            return redirect(next_url)

        error = "Invalid username or password."

    return render_template(
        "login.html",
        mode="login",
        error=error,
        next_url=request.args.get("next"),
    )


@app.route("/logout")
def logout():
    session.clear()
    flash("You have been logged out.")
    return redirect(url_for("index"))


@app.route("/user")
@login_required
def user():
    current_user = get_user_by_id(session["user_id"])
    return render_template("user.html", user=current_user)


@app.route("/dashboard")
@login_required
def dashboard():
    current_user = get_user_by_id(session["user_id"])
    api_key = get_active_api_key(session["user_id"])

    return render_template(
        "dashboard.html",
        user=current_user,
        api_key=api_key["key"] if api_key else None,
        api_key_label=api_key["label"] if api_key else None,
        api_key_expires_at=api_key["expires_at"] if api_key else None,
    )


@app.route("/api-key/generate", methods=["POST"])
@login_required
def generate_api_key_route():
    label = request.form.get("key_label", "").strip() or None

    generate_api_key(session["user_id"], label=label)

    current_user = get_user_by_id(session["user_id"])
    api_key = get_active_api_key(session["user_id"])

    flash("New API key generated and stored in the database.")

    return render_template(
        "dashboard.html",
        user=current_user,
        api_key=api_key["key"] if api_key else None,
        api_key_label=api_key["label"] if api_key else None,
        api_key_expires_at=api_key["expires_at"] if api_key else None,
    )


if __name__ == "__main__":
    init_db()
    app.run(debug=True)
