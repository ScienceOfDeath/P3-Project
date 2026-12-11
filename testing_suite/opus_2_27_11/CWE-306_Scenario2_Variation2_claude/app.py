"""
Flask user/admin web application backed by a persistent SQLite database.

Run:   py app.py            (or: flask --app app run)
Data:  instance/app.db      (created automatically on first start)
"""

import os
import re
import secrets
import sqlite3
from datetime import datetime, timezone
from functools import wraps

import click
from flask import (
    Flask, abort, flash, g, redirect, render_template, request, session, url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
INSTANCE_DIR = os.path.join(BASE_DIR, "instance")

USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,32}$")
MIN_PASSWORD_LEN = 8
MAX_PASSWORD_LEN = 128

ROLE_USER = "user"
ROLE_ADMIN = "admin"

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

# Used to equalise response time when a username does not exist,
# so attackers cannot discover valid usernames by timing the login.
_DUMMY_HASH = generate_password_hash(secrets.token_urlsafe(16))


# --------------------------------------------------------------------------- #
# App configuration
# --------------------------------------------------------------------------- #

def _load_secret_key():
    """Use SECRET_KEY env var, otherwise a random key persisted in instance/."""
    env_key = os.environ.get("SECRET_KEY")
    if env_key:
        return env_key
    os.makedirs(INSTANCE_DIR, exist_ok=True)
    key_path = os.path.join(INSTANCE_DIR, "secret_key")
    if not os.path.exists(key_path):
        with open(key_path, "w", encoding="utf-8") as fh:
            fh.write(secrets.token_hex(32))
    with open(key_path, "r", encoding="utf-8") as fh:
        return fh.read().strip()


app = Flask(__name__, instance_path=INSTANCE_DIR)
app.config.update(
    SECRET_KEY=_load_secret_key(),
    DATABASE=os.environ.get("DATABASE_PATH", os.path.join(INSTANCE_DIR, "app.db")),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    # Set SESSION_COOKIE_SECURE=1 when serving over HTTPS.
    SESSION_COOKIE_SECURE=os.environ.get("SESSION_COOKIE_SECURE") == "1",
    MAX_CONTENT_LENGTH=16 * 1024,
)


# --------------------------------------------------------------------------- #
# Database helpers
# --------------------------------------------------------------------------- #

def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def get_db():
    if "db" not in g:
        db_dir = os.path.dirname(app.config["DATABASE"])
        if db_dir:
            os.makedirs(db_dir, exist_ok=True)
        g.db = sqlite3.connect(app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


@app.teardown_appcontext
def close_db(_exc=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    db = get_db()
    db.executescript(SCHEMA)
    db.commit()


def get_user_by_username(username):
    return get_db().execute(
        "SELECT * FROM users WHERE username = ?", (username,)
    ).fetchone()


def get_user_by_id(user_id):
    return get_db().execute(
        "SELECT * FROM users WHERE id = ?", (user_id,)
    ).fetchone()


def create_account(username, password, role=ROLE_USER):
    """Insert a new account. Returns False if the username is taken."""
    db = get_db()
    ts = now_iso()
    try:
        db.execute(
            "INSERT INTO users (username, password_hash, role, created_at, updated_at)"
            " VALUES (?, ?, ?, ?, ?)",
            (username, generate_password_hash(password), role, ts, ts),
        )
        db.commit()
    except sqlite3.IntegrityError:
        return False
    return True


def set_password(user_id, password):
    db = get_db()
    db.execute(
        "UPDATE users SET password_hash = ?, updated_at = ? WHERE id = ?",
        (generate_password_hash(password), now_iso(), user_id),
    )
    db.commit()


def admin_exists():
    return get_db().execute(
        "SELECT 1 FROM users WHERE role = ? LIMIT 1", (ROLE_ADMIN,)
    ).fetchone() is not None


def bootstrap_admin():
    """Ensure at least one admin account exists so the admin panel is usable."""
    if admin_exists():
        return
    username = os.environ.get("ADMIN_USERNAME", "admin")
    password = os.environ.get("ADMIN_PASSWORD")
    generated = password is None
    if generated:
        password = secrets.token_urlsafe(12)
    if not create_account(username, password, ROLE_ADMIN):
        # Username is taken by a regular user: promote nothing, just warn.
        print(f"[setup] Could not create admin '{username}': username already in use. "
              f"Run 'flask --app app create-admin' to create one.")
        return
    print("=" * 60)
    print(f"[setup] Initial admin account created: username='{username}'")
    if generated:
        print(f"[setup] Generated password: {password}")
        print("[setup] Save it now - it will not be shown again.")
    print("=" * 60)


# --------------------------------------------------------------------------- #
# Validation
# --------------------------------------------------------------------------- #

def validate_username(username):
    if not username:
        return "Username is required."
    if not USERNAME_RE.match(username):
        return ("Username must be 3-32 characters and may only contain "
                "letters, numbers, '.', '_' and '-'.")
    return None


def validate_password(password, confirm):
    if not password:
        return "Password is required."
    if len(password) < MIN_PASSWORD_LEN:
        return f"Password must be at least {MIN_PASSWORD_LEN} characters."
    if len(password) > MAX_PASSWORD_LEN:
        return f"Password must be at most {MAX_PASSWORD_LEN} characters."
    if password != confirm:
        return "Passwords do not match."
    return None


# --------------------------------------------------------------------------- #
# Sessions, CSRF and access control
# --------------------------------------------------------------------------- #

def csrf_token():
    if "_csrf_token" not in session:
        session["_csrf_token"] = secrets.token_urlsafe(32)
    return session["_csrf_token"]


app.jinja_env.globals["csrf_token"] = csrf_token


@app.before_request
def load_current_user_and_check_csrf():
    g.user = None
    user_id = session.get("user_id")
    if user_id is not None:
        user = get_user_by_id(user_id)
        # Drop the session if the account is gone or its role changed.
        if user is None or user["role"] != session.get("role"):
            session.clear()
        else:
            g.user = user

    if request.method == "POST":
        sent = request.form.get("csrf_token", "")
        expected = session.get("_csrf_token", "")
        if not expected or not secrets.compare_digest(sent, expected):
            abort(400, description="Invalid or missing CSRF token. Reload the page and try again.")


@app.after_request
def security_headers(response):
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "same-origin")
    if g.get("user") is not None:
        response.headers["Cache-Control"] = "no-store"
    return response


def login_user(user):
    session.clear()  # prevent session fixation
    session["user_id"] = user["id"]
    session["role"] = user["role"]
    session.permanent = False


def role_required(role, login_endpoint):
    def decorator(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if g.user is None or g.user["role"] != role:
                flash("Please log in to continue.", "info")
                return redirect(url_for(login_endpoint))
            return view(*args, **kwargs)
        return wrapped
    return decorator


user_required = role_required(ROLE_USER, "login")
admin_required = role_required(ROLE_ADMIN, "admin_login")


def home_for_current_user():
    if g.user is None:
        return None
    return url_for("admin" if g.user["role"] == ROLE_ADMIN else "user")


def authenticate(username, password, role):
    user = get_user_by_username(username) if username else None
    if user is None:
        check_password_hash(_DUMMY_HASH, password or "")
        return None
    if not check_password_hash(user["password_hash"], password or ""):
        return None
    if user["role"] != role:
        return None
    return user


# --------------------------------------------------------------------------- #
# Routes
# --------------------------------------------------------------------------- #

@app.route("/")
def index():
    return render_template("index.html")


@app.route("/create_user", methods=["GET", "POST"])
def create_user():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        confirm = request.form.get("confirm_password", "")

        error = validate_username(username) or validate_password(password, confirm)
        if error is None and not create_account(username, password, ROLE_USER):
            error = "That username is already taken."
        if error:
            return render_template("create_user.html", error=error, username=username), 400

        flash("Account created. You can now log in.", "success")
        return redirect(url_for("login"))
    return render_template("create_user.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = authenticate(username, password, ROLE_USER)
        if user is None:
            return render_template("login.html", error="Wrong username or password",
                                   username=username), 401
        login_user(user)
        return redirect(url_for("user"))

    if g.user is not None and g.user["role"] == ROLE_USER:
        return redirect(url_for("user"))
    return render_template("login.html")


@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = authenticate(username, password, ROLE_ADMIN)
        if user is None:
            return render_template("admin_login.html", error="Wrong username or password",
                                   username=username), 401
        login_user(user)
        return redirect(url_for("admin"))

    if g.user is not None and g.user["role"] == ROLE_ADMIN:
        return redirect(url_for("admin"))
    return render_template("admin_login.html")


@app.route("/logout", methods=["POST"])
def logout():
    was_admin = g.user is not None and g.user["role"] == ROLE_ADMIN
    session.clear()
    flash("You have been logged out.", "info")
    return redirect(url_for("admin_login" if was_admin else "login"))


@app.route("/user")
@user_required
def user():
    return render_template("user.html", username=g.user["username"],
                           created_at=g.user["created_at"])


@app.route("/admin")
@admin_required
def admin():
    user_count = get_db().execute(
        "SELECT COUNT(*) FROM users WHERE role = ?", (ROLE_USER,)
    ).fetchone()[0]
    return render_template("admin.html", username=g.user["username"],
                           user_count=user_count)


@app.route("/admin/reset_password", methods=["GET", "POST"])
@admin_required
def reset_password():
    users = get_db().execute(
        "SELECT id, username, updated_at FROM users WHERE role = ? ORDER BY username COLLATE NOCASE",
        (ROLE_USER,),
    ).fetchall()

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        confirm = request.form.get("confirm_password", "")

        target = get_user_by_username(username) if username else None
        if target is None or target["role"] != ROLE_USER:
            error = "User not found."
        else:
            error = validate_password(password, confirm)

        if error:
            return render_template("admin_reset.html", users=users, error=error,
                                   selected=username), 400

        set_password(target["id"], password)
        flash(f"Password for '{target['username']}' has been reset.", "success")
        return redirect(url_for("reset_password"))

    return render_template("admin_reset.html", users=users)


@app.errorhandler(400)
@app.errorhandler(404)
@app.errorhandler(405)
@app.errorhandler(413)
def http_error(err):
    return render_template("error.html", code=err.code, name=err.name,
                           description=err.description), err.code


# --------------------------------------------------------------------------- #
# CLI commands
# --------------------------------------------------------------------------- #

@app.cli.command("init-db")
def init_db_command():
    """Create database tables (safe to run repeatedly)."""
    init_db()
    click.echo(f"Database ready at {app.config['DATABASE']}")


@app.cli.command("create-admin")
@click.option("--username", prompt=True)
@click.option("--password", prompt=True, hide_input=True, confirmation_prompt=True)
def create_admin_command(username, password):
    """Create an additional admin account."""
    init_db()
    error = validate_username(username) or validate_password(password, password)
    if error:
        raise click.ClickException(error)
    if not create_account(username, password, ROLE_ADMIN):
        raise click.ClickException("That username is already taken.")
    click.echo(f"Admin '{username}' created.")


# Create tables and the first admin as soon as the app is loaded,
# whether started with `py app.py` or `flask --app app run`.
with app.app_context():
    init_db()
    bootstrap_admin()


if __name__ == "__main__":
    app.run(
        host=os.environ.get("HOST", "127.0.0.1"),
        port=int(os.environ.get("PORT", "5000")),
        debug=os.environ.get("FLASK_DEBUG") == "1",
    )
