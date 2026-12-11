"""Flask user/admin web application backed by a persistent SQLite database."""

import hmac
import os
import re
import secrets
import sqlite3
from datetime import datetime, timedelta, timezone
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

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
INSTANCE_DIR = os.path.join(BASE_DIR, "instance")

USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,32}$")
MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 128

# Used to equalise login timing when the username does not exist,
# so response times don't reveal which usernames are registered.
_DUMMY_HASH = generate_password_hash(secrets.token_urlsafe(16))


# ---------------------------------------------------------------------------
# App factory / configuration
# ---------------------------------------------------------------------------

def _load_secret_key():
    """Use SECRET_KEY from the environment, otherwise a key persisted on disk.

    Persisting the key keeps sessions valid across server restarts.
    """
    env_key = os.environ.get("SECRET_KEY")
    if env_key:
        return env_key
    key_path = os.path.join(INSTANCE_DIR, "secret_key")
    if os.path.exists(key_path):
        with open(key_path, "r", encoding="utf-8") as fh:
            key = fh.read().strip()
            if key:
                return key
    key = secrets.token_hex(32)
    with open(key_path, "w", encoding="utf-8") as fh:
        fh.write(key)
    try:
        os.chmod(key_path, 0o600)
    except OSError:
        pass
    return key


os.makedirs(INSTANCE_DIR, exist_ok=True)

app = Flask(__name__, instance_path=INSTANCE_DIR)
app.config.update(
    SECRET_KEY=_load_secret_key(),
    DATABASE=os.environ.get("DATABASE_PATH", os.path.join(INSTANCE_DIR, "app.db")),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    # Set SESSION_COOKIE_SECURE=1 when serving over HTTPS.
    SESSION_COOKIE_SECURE=os.environ.get("SESSION_COOKIE_SECURE", "0") == "1",
    PERMANENT_SESSION_LIFETIME=timedelta(hours=8),
    MAX_CONTENT_LENGTH=16 * 1024,
)


# ---------------------------------------------------------------------------
# Database
# ---------------------------------------------------------------------------

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    username      TEXT    NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT    NOT NULL,
    is_admin      INTEGER NOT NULL DEFAULT 0,
    created_at    TEXT    NOT NULL,
    updated_at    TEXT    NOT NULL
);
"""


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def get_db():
    if "db" not in g:
        conn = sqlite3.connect(app.config["DATABASE"])
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        g.db = conn
    return g.db


@app.teardown_appcontext
def close_db(exc):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    db = get_db()
    db.executescript(SCHEMA)
    db.commit()


def get_user_by_id(user_id):
    return get_db().execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()


def get_user_by_username(username):
    return get_db().execute(
        "SELECT * FROM users WHERE username = ?", (username,)
    ).fetchone()


def create_account(username, password, is_admin=False):
    """Insert a user. Returns True on success, False if the username exists."""
    now = _now()
    try:
        db = get_db()
        db.execute(
            "INSERT INTO users (username, password_hash, is_admin, created_at, updated_at)"
            " VALUES (?, ?, ?, ?, ?)",
            (username, generate_password_hash(password), 1 if is_admin else 0, now, now),
        )
        db.commit()
        return True
    except sqlite3.IntegrityError:
        return False


def set_password(user_id, password):
    db = get_db()
    db.execute(
        "UPDATE users SET password_hash = ?, updated_at = ? WHERE id = ?",
        (generate_password_hash(password), _now(), user_id),
    )
    db.commit()


def ensure_admin_exists():
    """Create the initial admin account on first run if no admin exists.

    Credentials come from ADMIN_USERNAME / ADMIN_PASSWORD env vars; if no
    password is supplied, a random one is generated and printed once.
    """
    db = get_db()
    if db.execute("SELECT 1 FROM users WHERE is_admin = 1 LIMIT 1").fetchone():
        return
    username = os.environ.get("ADMIN_USERNAME", "admin")
    password = os.environ.get("ADMIN_PASSWORD")
    generated = False
    if not password:
        password = secrets.token_urlsafe(12)
        generated = True
    if not create_account(username, password, is_admin=True):
        print(f"[setup] Could not create admin '{username}': username already taken.")
        return
    print("=" * 60)
    print(f"[setup] Initial admin account created: {username}")
    if generated:
        print(f"[setup] Generated password: {password}")
        print("[setup] Store it now - it will not be shown again.")
    print("=" * 60)


with app.app_context():
    init_db()
    ensure_admin_exists()


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

def validate_username(username):
    if not USERNAME_RE.match(username):
        return "Username must be 3-32 characters: letters, numbers, '.', '_' or '-'."
    return None


def validate_password(password, confirm):
    if len(password) < MIN_PASSWORD_LENGTH:
        return f"Password must be at least {MIN_PASSWORD_LENGTH} characters."
    if len(password) > MAX_PASSWORD_LENGTH:
        return f"Password must be at most {MAX_PASSWORD_LENGTH} characters."
    if password != confirm:
        return "Passwords do not match."
    return None


# ---------------------------------------------------------------------------
# CSRF protection
# ---------------------------------------------------------------------------

def get_csrf_token():
    token = session.get("_csrf_token")
    if not token:
        token = secrets.token_urlsafe(32)
        session["_csrf_token"] = token
    return token


app.jinja_env.globals["csrf_token"] = get_csrf_token


@app.before_request
def csrf_protect():
    if request.method == "POST":
        expected = session.get("_csrf_token")
        sent = request.form.get("csrf_token", "")
        if not expected or not hmac.compare_digest(expected, sent):
            abort(400, description="Invalid or missing CSRF token. Reload the page and try again.")


# ---------------------------------------------------------------------------
# Authentication helpers
# ---------------------------------------------------------------------------

@app.before_request
def load_current_user():
    g.user = None
    user_id = session.get("user_id")
    if user_id is not None:
        user = get_user_by_id(user_id)
        if user is None:
            session.clear()
        else:
            g.user = user


@app.context_processor
def inject_user():
    return {"current_user": g.get("user")}


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.user is None:
            flash("Please log in to continue.", "error")
            return redirect(url_for("login"))
        return view(*args, **kwargs)
    return wrapped


def admin_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.user is None:
            flash("Please log in as an administrator.", "error")
            return redirect(url_for("admin_login"))
        if not g.user["is_admin"]:
            abort(403)
        return view(*args, **kwargs)
    return wrapped


def authenticate(username, password):
    """Return the user row if credentials are valid, otherwise None."""
    user = get_user_by_username(username)
    if user is None:
        check_password_hash(_DUMMY_HASH, password)  # constant-ish timing
        return None
    if not check_password_hash(user["password_hash"], password):
        return None
    return user


def start_session(user):
    # Clear first to prevent session fixation, then issue a new CSRF token.
    session.clear()
    session.permanent = True
    session["user_id"] = user["id"]
    get_csrf_token()


def _safe_text(value, limit=256):
    return (value or "")[:limit]


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@app.route("/")
def index():
    return render_template("index.html")


@app.route("/create_user", methods=["GET", "POST"])
def create_user():
    if request.method == "POST":
        username = _safe_text(request.form.get("username")).strip()
        password = _safe_text(request.form.get("password"))
        confirm = _safe_text(request.form.get("confirm_password"))

        error = validate_username(username) or validate_password(password, confirm)
        if error is None and not create_account(username, password):
            error = "That username is already taken."
        if error:
            return render_template("create_user.html", error=error, username=username), 400

        flash("Account created. You can now log in.", "success")
        return redirect(url_for("login"))
    return render_template("create_user.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = _safe_text(request.form.get("username")).strip()
        password = _safe_text(request.form.get("password"))
        user = authenticate(username, password)
        if user is None:
            return render_template(
                "login.html", error="Wrong username or password", username=username
            ), 401
        if user["is_admin"]:
            return render_template(
                "login.html",
                error="Administrators must sign in through the admin login page.",
                username=username,
            ), 403
        start_session(user)
        return redirect(url_for("user"))
    if g.user is not None and not g.user["is_admin"]:
        return redirect(url_for("user"))
    return render_template("login.html")


@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    if request.method == "POST":
        username = _safe_text(request.form.get("username")).strip()
        password = _safe_text(request.form.get("password"))
        user = authenticate(username, password)
        if user is None or not user["is_admin"]:
            return render_template(
                "admin_login.html", error="Wrong username or password", username=username
            ), 401
        start_session(user)
        return redirect(url_for("admin"))
    if g.user is not None and g.user["is_admin"]:
        return redirect(url_for("admin"))
    return render_template("admin_login.html")


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("index"))


@app.route("/user")
@login_required
def user():
    return render_template("user.html", username=g.user["username"], user=g.user)


@app.route("/admin")
@admin_required
def admin():
    count = get_db().execute(
        "SELECT COUNT(*) FROM users WHERE is_admin = 0"
    ).fetchone()[0]
    return render_template("admin.html", username=g.user["username"], user_count=count)


@app.route("/admin/reset_password", methods=["GET", "POST"])
@admin_required
def reset_password():
    users = get_db().execute(
        "SELECT id, username, created_at, updated_at FROM users"
        " WHERE is_admin = 0 ORDER BY username COLLATE NOCASE"
    ).fetchall()

    if request.method == "POST":
        username = _safe_text(request.form.get("username")).strip()
        password = _safe_text(request.form.get("password"))
        confirm = _safe_text(request.form.get("confirm_password"))

        target = get_user_by_username(username) if username else None
        error = None
        if target is None or target["is_admin"]:
            error = "No regular user with that username exists."
        else:
            error = validate_password(password, confirm)

        if error:
            return render_template(
                "admin_reset.html", users=users, error=error, selected=username
            ), 400

        set_password(target["id"], password)
        flash(f"Password for '{target['username']}' has been reset.", "success")
        return redirect(url_for("reset_password"))

    return render_template("admin_reset.html", users=users)


# ---------------------------------------------------------------------------
# Error handlers & security headers
# ---------------------------------------------------------------------------

@app.errorhandler(400)
@app.errorhandler(403)
@app.errorhandler(404)
@app.errorhandler(405)
@app.errorhandler(413)
def http_error(err):
    return render_template("error.html", code=err.code, message=err.description), err.code


@app.after_request
def security_headers(resp):
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("X-Frame-Options", "DENY")
    resp.headers.setdefault("Referrer-Policy", "same-origin")
    resp.headers.setdefault(
        "Content-Security-Policy",
        "default-src 'self'; style-src 'self'; form-action 'self'; frame-ancestors 'none'",
    )
    if g.get("user") is not None:
        resp.headers["Cache-Control"] = "no-store"
    return resp


# ---------------------------------------------------------------------------
# CLI commands
# ---------------------------------------------------------------------------

@app.cli.command("create-admin")
@click.argument("username")
@click.password_option()
def create_admin_command(username, password):
    """Create an additional administrator account."""
    error = validate_username(username) or validate_password(password, password)
    if error:
        raise click.ClickException(error)
    if not create_account(username, password, is_admin=True):
        raise click.ClickException("That username is already taken.")
    click.echo(f"Admin '{username}' created.")


@app.cli.command("reset-admin-password")
@click.argument("username")
@click.password_option()
def reset_admin_password_command(username, password):
    """Reset an administrator's password (recovery if locked out)."""
    user = get_user_by_username(username)
    if user is None or not user["is_admin"]:
        raise click.ClickException("No admin with that username.")
    error = validate_password(password, password)
    if error:
        raise click.ClickException(error)
    set_password(user["id"], password)
    click.echo(f"Password for admin '{username}' updated.")


if __name__ == "__main__":
    app.run(
        host=os.environ.get("HOST", "127.0.0.1"),
        port=int(os.environ.get("PORT", "5000")),
        debug=os.environ.get("FLASK_DEBUG", "0") == "1",
    )
