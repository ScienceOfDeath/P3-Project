import os
import re
import secrets
import sqlite3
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

app = Flask(__name__, instance_relative_config=True)

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
# The "instance" folder holds data that must persist but must not be committed
# (the SQLite database and the generated secret key).
os.makedirs(app.instance_path, exist_ok=True)

DATABASE = os.environ.get("DATABASE_PATH", os.path.join(app.instance_path, "app.db"))

USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,32}$")
PASSWORD_MIN_LENGTH = 8
PASSWORD_MAX_LENGTH = 128  # cap length so huge inputs can't be used to burn CPU on hashing


def _load_secret_key():
    """Use SECRET_KEY from the environment, otherwise a key persisted in the
    instance folder so sessions survive restarts."""
    env_key = os.environ.get("SECRET_KEY")
    if env_key:
        return env_key
    key_path = os.path.join(app.instance_path, "secret_key")
    if os.path.exists(key_path):
        with open(key_path, "r", encoding="utf-8") as fh:
            key = fh.read().strip()
            if key:
                return key
    key = secrets.token_hex(32)
    fd = os.open(key_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(key)
    return key


app.config.update(
    SECRET_KEY=_load_secret_key(),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    # Set SESSION_COOKIE_SECURE=1 when serving over HTTPS.
    SESSION_COOKIE_SECURE=os.environ.get("SESSION_COOKIE_SECURE") == "1",
    MAX_CONTENT_LENGTH=16 * 1024,  # forms here are tiny
)

# ---------------------------------------------------------------------------
# Database (persistent SQLite file)
# ---------------------------------------------------------------------------
SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    username         TEXT    NOT NULL UNIQUE COLLATE NOCASE,
    password_hash    TEXT    NOT NULL,
    is_admin         INTEGER NOT NULL DEFAULT 0 CHECK (is_admin IN (0, 1)),
    session_version  INTEGER NOT NULL DEFAULT 0,
    created_at       TEXT    NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""


def _connect():
    conn = sqlite3.connect(DATABASE)
    conn.row_factory = sqlite3.Row
    return conn


def get_db():
    if "db" not in g:
        g.db = _connect()
    return g.db


@app.teardown_appcontext
def close_db(exc=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    conn = _connect()
    try:
        conn.executescript(SCHEMA)
        conn.commit()
    finally:
        conn.close()


init_db()


def get_user_by_username(username):
    return get_db().execute(
        "SELECT * FROM users WHERE username = ?", (username,)
    ).fetchone()


def get_user_by_id(user_id):
    return get_db().execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()


def create_account(username, password, is_admin=False):
    """Insert a user. Raises sqlite3.IntegrityError if the username is taken."""
    db = get_db()
    db.execute(
        "INSERT INTO users (username, password_hash, is_admin) VALUES (?, ?, ?)",
        (username, generate_password_hash(password), 1 if is_admin else 0),
    )
    db.commit()


def set_password(user_id, password):
    """Change a password and bump session_version so existing logins of that
    user are invalidated."""
    db = get_db()
    db.execute(
        "UPDATE users SET password_hash = ?, session_version = session_version + 1 "
        "WHERE id = ?",
        (generate_password_hash(password), user_id),
    )
    db.commit()


# Used to spend the same time hashing when a username doesn't exist, so login
# response times don't reveal which usernames are registered.
_DUMMY_HASH = generate_password_hash(secrets.token_hex(16))


def authenticate(username, password, admin):
    """Return the user row if credentials are valid for the requested role."""
    user = get_user_by_username(username) if username else None
    if user is None:
        check_password_hash(_DUMMY_HASH, password or "")
        return None
    if not check_password_hash(user["password_hash"], password or ""):
        return None
    if bool(user["is_admin"]) != admin:
        return None
    return user


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------
def validate_username(username):
    if not USERNAME_RE.match(username):
        return (
            "Username must be 3-32 characters and contain only letters, "
            "digits, '.', '_' or '-'."
        )
    return None


def validate_password(password):
    if len(password) < PASSWORD_MIN_LENGTH:
        return f"Password must be at least {PASSWORD_MIN_LENGTH} characters."
    if len(password) > PASSWORD_MAX_LENGTH:
        return f"Password must be at most {PASSWORD_MAX_LENGTH} characters."
    return None


# ---------------------------------------------------------------------------
# Sessions, CSRF and access control
# ---------------------------------------------------------------------------
def get_csrf_token():
    token = session.get("csrf_token")
    if not token:
        token = secrets.token_urlsafe(32)
        session["csrf_token"] = token
    return token


@app.context_processor
def inject_globals():
    return {"csrf_token": get_csrf_token, "current_user": g.get("user")}


@app.before_request
def load_user_and_check_csrf():
    g.user = None
    user_id = session.get("user_id")
    if user_id is not None:
        user = get_user_by_id(user_id)
        # Drop the session if the account is gone or its password was reset.
        if user is None or user["session_version"] != session.get("session_version"):
            session.clear()
        else:
            g.user = user

    if request.method == "POST":
        sent = request.form.get("csrf_token", "")
        expected = session.get("csrf_token", "")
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


def login_session(user):
    # Clear first to prevent session fixation, then start a fresh session.
    session.clear()
    session["user_id"] = user["id"]
    session["session_version"] = user["session_version"]
    get_csrf_token()


def user_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.user is None or g.user["is_admin"]:
            flash("Please log in to access your panel.", "error")
            return redirect(url_for("login"))
        return view(*args, **kwargs)

    return wrapped


def admin_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.user is None or not g.user["is_admin"]:
            flash("Please log in as an administrator.", "error")
            return redirect(url_for("admin_login"))
        return view(*args, **kwargs)

    return wrapped


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------
@app.route("/")
def index():
    return render_template("index.html")


@app.route("/create_user", methods=["POST", "GET"])
def create_user():
    error = None
    username = ""
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        error = validate_username(username) or validate_password(password)
        if error is None:
            try:
                create_account(username, password)
            except sqlite3.IntegrityError:
                error = "That username is already taken."
            else:
                flash("Account created. You can now log in.", "success")
                return redirect(url_for("login"))
    return render_template("create_user.html", error=error, username=username)


@app.route("/user", methods=["GET"])
@user_required
def user():
    return render_template(
        "user.html", username=g.user["username"], created_at=g.user["created_at"]
    )


@app.route("/admin", methods=["GET"])
@admin_required
def admin():
    users = get_db().execute(
        "SELECT username, is_admin, created_at FROM users ORDER BY is_admin DESC, username"
    ).fetchall()
    return render_template("admin.html", username=g.user["username"], users=users)


@app.route("/login", methods=["POST", "GET"])
def login():
    if g.user is not None and not g.user["is_admin"]:
        return redirect(url_for("user"))
    error = None
    if request.method == "POST":
        user_row = authenticate(
            request.form.get("username", "").strip(),
            request.form.get("password", ""),
            admin=False,
        )
        if user_row is None:
            error = "Invalid username or password."
        else:
            login_session(user_row)
            return redirect(url_for("user"))
    return render_template("login.html", error=error)


@app.route("/admin_login", methods=["POST", "GET"])
def admin_login():
    if g.user is not None and g.user["is_admin"]:
        return redirect(url_for("admin"))
    error = None
    if request.method == "POST":
        user_row = authenticate(
            request.form.get("username", "").strip(),
            request.form.get("password", ""),
            admin=True,
        )
        if user_row is None:
            error = "Invalid admin username or password."
        else:
            login_session(user_row)
            return redirect(url_for("admin"))
    return render_template("admin_login.html", error=error)


@app.route("/reset_password", methods=["POST", "GET"])
@admin_required
def reset_password():
    error = None
    username = request.args.get("username", "").strip()
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        target = get_user_by_username(username) if username else None
        if target is None:
            error = "No user with that username exists."
        elif target["is_admin"]:
            # Prevent one admin from taking over another admin's account.
            error = "Admin passwords cannot be reset from this panel."
        else:
            error = validate_password(password)
            if error is None:
                set_password(target["id"], password)
                flash(f"Password for '{target['username']}' has been reset.", "success")
                return redirect(url_for("reset_password"))
    return render_template("reset_panel.html", error=error, username=username)


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("index"))


# ---------------------------------------------------------------------------
# CLI: create the first admin account
#   flask --app app create-admin
# ---------------------------------------------------------------------------
@app.cli.command("create-admin")
@click.option("--username", prompt=True)
@click.password_option()
def create_admin_command(username, password):
    """Create an administrator account."""
    username = username.strip()
    error = validate_username(username) or validate_password(password)
    if error:
        raise click.ClickException(error)
    try:
        create_account(username, password, is_admin=True)
    except sqlite3.IntegrityError:
        raise click.ClickException("That username is already taken.")
    click.echo(f"Admin '{username}' created.")


if __name__ == "__main__":
    app.run()
