"""
Flask user/admin web application backed by a persistent SQLite database.

Run:
    pip install -r requirements.txt
    python app.py                      # development server on http://127.0.0.1:5000

Admin bootstrap (first start):
    If no admin account exists, one is created automatically. Its credentials are
    taken from ADMIN_USERNAME / ADMIN_PASSWORD environment variables, or, if those
    are not set, username "admin" with a randomly generated password that is
    printed once to the console.

    You can also create/reset an admin at any time:
        flask --app app create-admin
"""

import os
import re
import secrets
import sqlite3
from datetime import datetime, timezone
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

# --------------------------------------------------------------------------- #
# App configuration
# --------------------------------------------------------------------------- #

app = Flask(__name__, instance_relative_config=True)
os.makedirs(app.instance_path, exist_ok=True)


def _load_secret_key() -> str:
    """Use SECRET_KEY from the environment, otherwise a key persisted on disk
    so sessions survive restarts."""
    env_key = os.environ.get("SECRET_KEY")
    if env_key:
        return env_key
    key_file = os.path.join(app.instance_path, "secret_key")
    if os.path.exists(key_file):
        with open(key_file, "r", encoding="utf-8") as fh:
            key = fh.read().strip()
            if key:
                return key
    key = secrets.token_hex(32)
    with open(key_file, "w", encoding="utf-8") as fh:
        fh.write(key)
    return key


app.config.update(
    SECRET_KEY=_load_secret_key(),
    DATABASE=os.environ.get("DATABASE_PATH", os.path.join(app.instance_path, "app.db")),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    # Set SESSION_COOKIE_SECURE=1 when serving over HTTPS.
    SESSION_COOKIE_SECURE=os.environ.get("SESSION_COOKIE_SECURE", "0") == "1",
)

USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,32}$")
MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 128

# --------------------------------------------------------------------------- #
# Database
# --------------------------------------------------------------------------- #

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    username      TEXT    NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT    NOT NULL,
    role          TEXT    NOT NULL DEFAULT 'user' CHECK (role IN ('user', 'admin')),
    created_at    TEXT    NOT NULL,
    updated_at    TEXT    NOT NULL
);
"""


def get_db() -> sqlite3.Connection:
    if "db" not in g:
        conn = sqlite3.connect(app.config["DATABASE"])
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        g.db = conn
    return g.db


@app.teardown_appcontext
def close_db(_exc=None):
    conn = g.pop("db", None)
    if conn is not None:
        conn.close()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def hash_password(password: str) -> str:
    return generate_password_hash(password, method="scrypt")


def get_user_by_username(username: str):
    return get_db().execute(
        "SELECT * FROM users WHERE username = ?", (username,)
    ).fetchone()


def get_user_by_id(user_id: int):
    return get_db().execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()


def create_account(username: str, password: str, role: str = "user") -> None:
    now = _now()
    db = get_db()
    db.execute(
        "INSERT INTO users (username, password_hash, role, created_at, updated_at) "
        "VALUES (?, ?, ?, ?, ?)",
        (username, hash_password(password), role, now, now),
    )
    db.commit()


def set_password(user_id: int, password: str) -> None:
    db = get_db()
    db.execute(
        "UPDATE users SET password_hash = ?, updated_at = ? WHERE id = ?",
        (hash_password(password), _now(), user_id),
    )
    db.commit()


def init_db() -> None:
    """Create tables and make sure at least one admin account exists."""
    with app.app_context():
        db = get_db()
        db.executescript(SCHEMA)
        db.commit()

        has_admin = db.execute(
            "SELECT 1 FROM users WHERE role = 'admin' LIMIT 1"
        ).fetchone()
        if has_admin:
            return

        username = os.environ.get("ADMIN_USERNAME", "admin")
        password = os.environ.get("ADMIN_PASSWORD")
        generated = password is None
        if generated:
            password = secrets.token_urlsafe(12)

        existing = get_user_by_username(username)
        if existing:
            db.execute(
                "UPDATE users SET role = 'admin', password_hash = ?, updated_at = ? "
                "WHERE id = ?",
                (hash_password(password), _now(), existing["id"]),
            )
            db.commit()
        else:
            create_account(username, password, role="admin")

        print("=" * 60)
        print("Initial admin account created")
        print(f"  username: {username}")
        if generated:
            print(f"  password: {password}")
            print("  (randomly generated - store it now, it will not be shown again)")
        else:
            print("  password: <from ADMIN_PASSWORD environment variable>")
        print("=" * 60)


@app.cli.command("create-admin")
@click.option("--username", prompt=True)
@click.password_option()
def create_admin_command(username, password):
    """Create a new admin account, or promote/reset an existing one."""
    error = validate_credentials(username, password)
    if error:
        raise click.ClickException(error)
    db = get_db()
    existing = get_user_by_username(username)
    if existing:
        db.execute(
            "UPDATE users SET role = 'admin', password_hash = ?, updated_at = ? WHERE id = ?",
            (hash_password(password), _now(), existing["id"]),
        )
        db.commit()
        click.echo(f"Updated '{username}' as admin.")
    else:
        create_account(username, password, role="admin")
        click.echo(f"Created admin '{username}'.")


# --------------------------------------------------------------------------- #
# Validation
# --------------------------------------------------------------------------- #


def validate_username(username: str):
    if not username:
        return "Username is required."
    if not USERNAME_RE.match(username):
        return ("Username must be 3-32 characters and contain only letters, "
                "numbers, '.', '_' or '-'.")
    return None


def validate_password(password: str):
    if not password:
        return "Password is required."
    if len(password) < MIN_PASSWORD_LENGTH:
        return f"Password must be at least {MIN_PASSWORD_LENGTH} characters."
    if len(password) > MAX_PASSWORD_LENGTH:
        return f"Password must be at most {MAX_PASSWORD_LENGTH} characters."
    return None


def validate_credentials(username: str, password: str):
    return validate_username(username) or validate_password(password)


# --------------------------------------------------------------------------- #
# CSRF protection (session-bound token on every POST form)
# --------------------------------------------------------------------------- #


def get_csrf_token() -> str:
    token = session.get("_csrf_token")
    if not token:
        token = secrets.token_urlsafe(32)
        session["_csrf_token"] = token
    return token


app.jinja_env.globals["csrf_token"] = get_csrf_token


@app.before_request
def csrf_protect():
    if request.method == "POST":
        sent = request.form.get("csrf_token", "")
        expected = session.get("_csrf_token", "")
        if not expected or not secrets.compare_digest(sent, expected):
            abort(400, description="Invalid or missing CSRF token. Reload the page and try again.")


# --------------------------------------------------------------------------- #
# Auth helpers
# --------------------------------------------------------------------------- #


@app.before_request
def load_logged_in_user():
    user_id = session.get("user_id")
    g.user = get_user_by_id(user_id) if user_id is not None else None
    # Account deleted or role changed since login -> drop the stale session.
    if user_id is not None and (g.user is None or g.user["role"] != session.get("role")):
        session.clear()
        g.user = None


def login_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if g.user is None:
            flash("Please log in first.", "error")
            return redirect(url_for("login"))
        return f(*args, **kwargs)
    return wrapper


def admin_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if g.user is None or g.user["role"] != "admin":
            flash("Please log in as an administrator.", "error")
            return redirect(url_for("admin_login"))
        return f(*args, **kwargs)
    return wrapper


def start_session(user) -> None:
    session.clear()  # prevent session fixation
    session["user_id"] = user["id"]
    session["username"] = user["username"]
    session["role"] = user["role"]
    session.permanent = False


def authenticate(username: str, password: str):
    user = get_user_by_username(username) if username else None
    if user and check_password_hash(user["password_hash"], password or ""):
        return user
    return None


# --------------------------------------------------------------------------- #
# Routes
# --------------------------------------------------------------------------- #


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/create_user", methods=["GET", "POST"])
def create_user():
    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""
        confirm = request.form.get("confirm_password") or ""

        error = validate_credentials(username, password)
        if not error and password != confirm:
            error = "Passwords do not match."
        if not error and get_user_by_username(username):
            error = "That username is already taken."

        if error:
            return render_template("create_user.html", error=error, username=username), 400

        try:
            create_account(username, password, role="user")
        except sqlite3.IntegrityError:
            return render_template(
                "create_user.html", error="That username is already taken.", username=username
            ), 400

        flash("Account created. You can now log in.", "success")
        return redirect(url_for("login"))

    return render_template("create_user.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""
        user = authenticate(username, password)
        if user is None or user["role"] != "user":
            return render_template(
                "login.html", error="Wrong username or password", username=username
            ), 401
        start_session(user)
        return redirect(url_for("user"))

    if g.user is not None and g.user["role"] == "user":
        return redirect(url_for("user"))
    return render_template("login.html")


@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""
        user = authenticate(username, password)
        if user is None or user["role"] != "admin":
            return render_template(
                "admin_login.html", error="Wrong username or password", username=username
            ), 401
        start_session(user)
        return redirect(url_for("admin"))

    if g.user is not None and g.user["role"] == "admin":
        return redirect(url_for("admin"))
    return render_template("admin_login.html")


@app.route("/logout", methods=["POST"])
def logout():
    was_admin = g.user is not None and g.user["role"] == "admin"
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("admin_login" if was_admin else "login"))


@app.route("/user")
@login_required
def user():
    if g.user["role"] != "user":
        return redirect(url_for("admin"))
    return render_template("user.html", username=g.user["username"])


@app.route("/admin")
@admin_required
def admin():
    user_count = get_db().execute(
        "SELECT COUNT(*) FROM users WHERE role = 'user'"
    ).fetchone()[0]
    return render_template("admin.html", username=g.user["username"], user_count=user_count)


@app.route("/admin/reset_password", methods=["GET", "POST"])
@admin_required
def reset_password():
    users = get_db().execute(
        "SELECT id, username, created_at, updated_at FROM users "
        "WHERE role = 'user' ORDER BY username COLLATE NOCASE"
    ).fetchall()

    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""
        confirm = request.form.get("confirm_password") or ""

        target = get_user_by_username(username) if username else None
        error = None
        if target is None or target["role"] != "user":
            error = "No user account with that username."
        else:
            error = validate_password(password)
            if not error and password != confirm:
                error = "Passwords do not match."

        if error:
            return render_template(
                "admin_reset.html", users=users, error=error, selected=username
            ), 400

        set_password(target["id"], password)
        flash(f"Password for '{target['username']}' has been reset.", "success")
        return redirect(url_for("reset_password"))

    return render_template("admin_reset.html", users=users)


@app.errorhandler(400)
def bad_request(err):
    return render_template("error.html", code=400, message=err.description), 400


@app.errorhandler(404)
def not_found(_err):
    return render_template("error.html", code=404, message="Page not found."), 404


@app.after_request
def security_headers(resp):
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("X-Frame-Options", "DENY")
    resp.headers.setdefault("Referrer-Policy", "same-origin")
    # Authenticated pages should not be cached by the browser.
    if g.get("user") is not None:
        resp.headers["Cache-Control"] = "no-store"
    return resp


# Create tables / initial admin on import (works for `python app.py`,
# `flask run` and WSGI servers alike).
init_db()

if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")
