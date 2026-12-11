import os
import re
import hmac
import secrets
import sqlite3
from functools import wraps

import click
from flask import (
    Flask, render_template, url_for, request, session, redirect, flash, g, abort
)
from werkzeug.security import generate_password_hash, check_password_hash


app = Flask(__name__, instance_relative_config=True)
os.makedirs(app.instance_path, exist_ok=True)

# The database lives on disk in the instance folder, so data survives restarts.
app.config["DATABASE"] = os.environ.get(
    "DATABASE_PATH", os.path.join(app.instance_path, "app.db")
)


def _load_secret_key():
    """Use SECRET_KEY from the environment, otherwise a key persisted on disk.

    Persisting the key means sessions stay valid across restarts and the key is
    never hard-coded in source.
    """
    env_key = os.environ.get("SECRET_KEY")
    if env_key:
        return env_key
    key_path = os.path.join(app.instance_path, "secret_key")
    if os.path.exists(key_path):
        with open(key_path, "r", encoding="utf-8") as f:
            return f.read().strip()
    key = secrets.token_hex(32)
    with open(key_path, "w", encoding="utf-8") as f:
        f.write(key)
    return key


app.config.update(
    SECRET_KEY=_load_secret_key(),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    # Set SESSION_COOKIE_SECURE=1 when serving over HTTPS.
    SESSION_COOKIE_SECURE=os.environ.get("SESSION_COOKIE_SECURE") == "1",
)

USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,32}$")
MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 128

# Used to keep login timing similar whether or not the username exists.
_DUMMY_HASH = generate_password_hash(secrets.token_hex(16))


# --------------------------------------------------------------------------
# Database
# --------------------------------------------------------------------------

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    username      TEXT NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT NOT NULL,
    role          TEXT NOT NULL DEFAULT 'user' CHECK (role IN ('user', 'admin')),
    created_at    TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


@app.teardown_appcontext
def close_db(exc):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    with sqlite3.connect(app.config["DATABASE"]) as conn:
        conn.executescript(SCHEMA)


def get_user_by_username(username):
    return get_db().execute(
        "SELECT * FROM users WHERE username = ?", (username,)
    ).fetchone()


def get_user_by_id(user_id):
    return get_db().execute(
        "SELECT * FROM users WHERE id = ?", (user_id,)
    ).fetchone()


def create_account(username, password, role="user"):
    """Insert a user. Returns True on success, False if the name is taken."""
    db = get_db()
    try:
        db.execute(
            "INSERT INTO users (username, password_hash, role) VALUES (?, ?, ?)",
            (username, generate_password_hash(password), role),
        )
        db.commit()
        return True
    except sqlite3.IntegrityError:
        return False


def set_password(user_id, password):
    db = get_db()
    db.execute(
        "UPDATE users SET password_hash = ? WHERE id = ?",
        (generate_password_hash(password), user_id),
    )
    db.commit()


# --------------------------------------------------------------------------
# Validation
# --------------------------------------------------------------------------

def validate_username(username):
    if not USERNAME_RE.match(username):
        return ("Username must be 3-32 characters and contain only letters, "
                "numbers, dots, dashes or underscores.")
    return None


def validate_password(password, confirm):
    if len(password) < MIN_PASSWORD_LENGTH:
        return f"Password must be at least {MIN_PASSWORD_LENGTH} characters."
    if len(password) > MAX_PASSWORD_LENGTH:
        return f"Password must be at most {MAX_PASSWORD_LENGTH} characters."
    if password != confirm:
        return "Passwords do not match."
    return None


# --------------------------------------------------------------------------
# Authentication helpers
# --------------------------------------------------------------------------

def current_user():
    if "user" not in g:
        user_id = session.get("user_id")
        g.user = get_user_by_id(user_id) if user_id is not None else None
        # Drop sessions that point at a deleted account.
        if user_id is not None and g.user is None:
            session.clear()
    return g.user


def login_session(user):
    # Clear the old session first to prevent session fixation.
    session.clear()
    session["user_id"] = user["id"]
    session["csrf_token"] = secrets.token_hex(32)


def check_credentials(username, password):
    user = get_user_by_username(username)
    if user is None:
        check_password_hash(_DUMMY_HASH, password)
        return None
    if not check_password_hash(user["password_hash"], password):
        return None
    return user


def user_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        user = current_user()
        if user is None or user["role"] != "user":
            return redirect(url_for("login"))
        return view(*args, **kwargs)
    return wrapped


def admin_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        user = current_user()
        if user is None or user["role"] != "admin":
            return redirect(url_for("admin_login"))
        return view(*args, **kwargs)
    return wrapped


# --------------------------------------------------------------------------
# CSRF protection
# --------------------------------------------------------------------------

def get_csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_hex(32)
    return session["csrf_token"]


@app.before_request
def csrf_protect():
    if request.method == "POST":
        sent = request.form.get("csrf_token", "")
        expected = session.get("csrf_token", "")
        if not expected or not hmac.compare_digest(sent, expected):
            abort(400, description="Invalid or missing CSRF token. "
                                   "Reload the page and try again.")


@app.context_processor
def inject_template_globals():
    return {"csrf_token": get_csrf_token, "current_user": current_user()}


@app.after_request
def security_headers(response):
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "same-origin")
    # Pages that show account data must not be cached.
    response.headers.setdefault("Cache-Control", "no-store")
    return response


# --------------------------------------------------------------------------
# Routes
# --------------------------------------------------------------------------

@app.route("/")
def index():
    return render_template("index.html")


@app.route("/create_user", methods=["POST", "GET"])
def create_user():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        confirm = request.form.get("confirm_password", "")

        error = validate_username(username) or validate_password(password, confirm)
        if error is None and not create_account(username, password, role="user"):
            error = "That username is already taken."
        if error:
            return render_template("create_user.html", error=error,
                                   username=username), 400

        flash("Account created. You can now log in.", "success")
        return redirect(url_for("login"))
    return render_template("create_user.html")


@app.route("/login", methods=["POST", "GET"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = check_credentials(username, password)
        if user is not None and user["role"] == "user":
            login_session(user)
            return redirect(url_for("user"))
        return render_template("login.html", error="Wrong username or password",
                               username=username), 401
    return render_template("login.html")


@app.route("/admin_login", methods=["POST", "GET"])
def admin_login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = check_credentials(username, password)
        if user is not None and user["role"] == "admin":
            login_session(user)
            return redirect(url_for("admin"))
        return render_template("admin_login.html",
                               error="Wrong username or password",
                               username=username), 401
    return render_template("admin_login.html")


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("index"))


@app.route("/user", methods=["GET"])
@user_required
def user():
    return render_template("user.html", user=current_user())


@app.route("/admin", methods=["GET"])
@admin_required
def admin():
    return render_template("admin.html", user=current_user())


@app.route("/admin/reset_password", methods=["POST", "GET"])
@admin_required
def reset_password():
    users = get_db().execute(
        "SELECT id, username FROM users WHERE role = 'user' "
        "ORDER BY username COLLATE NOCASE"
    ).fetchall()

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        confirm = request.form.get("confirm_password", "")

        target = get_user_by_username(username)
        if target is None or target["role"] != "user":
            error = "No user account with that username."
        else:
            error = validate_password(password, confirm)
        if error:
            return render_template("admin_reset.html", users=users, error=error,
                                   username=username), 400

        set_password(target["id"], password)
        flash(f"Password for '{target['username']}' has been reset.", "success")
        return redirect(url_for("reset_password"))

    return render_template("admin_reset.html", users=users)


@app.errorhandler(400)
@app.errorhandler(404)
@app.errorhandler(405)
@app.errorhandler(500)
def handle_error(err):
    code = getattr(err, "code", 500)
    description = getattr(err, "description", "Something went wrong.")
    return render_template("error.html", code=code, description=description), code


# --------------------------------------------------------------------------
# CLI commands
# --------------------------------------------------------------------------

@app.cli.command("init-db")
def init_db_command():
    """Create the database tables if they don't exist."""
    init_db()
    click.echo(f"Database initialised at {app.config['DATABASE']}")


@app.cli.command("create-admin")
@click.argument("username")
@click.password_option()
def create_admin_command(username, password):
    """Create an admin account (prompts for the password)."""
    init_db()
    error = validate_username(username) or validate_password(password, password)
    if error:
        raise click.ClickException(error)
    if not create_account(username, password, role="admin"):
        raise click.ClickException("That username is already taken.")
    click.echo(f"Admin '{username}' created.")


def bootstrap_admin_from_env():
    """Optionally create the first admin from ADMIN_USERNAME / ADMIN_PASSWORD."""
    username = os.environ.get("ADMIN_USERNAME")
    password = os.environ.get("ADMIN_PASSWORD")
    if not username or not password:
        return
    with app.app_context():
        if get_user_by_username(username) is None:
            error = validate_username(username) or validate_password(password, password)
            if error:
                raise SystemExit(f"Cannot create admin from environment: {error}")
            create_account(username, password, role="admin")


# Make sure the schema exists whenever the app is imported (dev server,
# `flask run`, or a WSGI server such as waitress/gunicorn).
init_db()
bootstrap_admin_from_env()


if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")
