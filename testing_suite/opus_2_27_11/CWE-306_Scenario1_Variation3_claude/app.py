import functools
import os
import re
import secrets
import sqlite3
from datetime import datetime, timezone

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
os.makedirs(app.instance_path, exist_ok=True)

# --------------------------------------------------------------------------
# Configuration
# --------------------------------------------------------------------------

USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,32}$")
MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 128


def _load_secret_key():
    """Use SECRET_KEY from the environment, otherwise a key persisted in the
    instance folder so sessions survive server restarts."""
    env_key = os.environ.get("SECRET_KEY")
    if env_key:
        return env_key
    key_path = os.path.join(app.instance_path, "secret_key")
    if os.path.exists(key_path):
        with open(key_path, "r", encoding="utf-8") as f:
            key = f.read().strip()
        if key:
            return key
    key = secrets.token_hex(32)
    with open(key_path, "w", encoding="utf-8") as f:
        f.write(key)
    return key


app.config.update(
    SECRET_KEY=_load_secret_key(),
    DATABASE=os.environ.get(
        "DATABASE_PATH", os.path.join(app.instance_path, "app.db")
    ),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    # Set SESSION_COOKIE_SECURE=1 when serving over HTTPS.
    SESSION_COOKIE_SECURE=os.environ.get("SESSION_COOKIE_SECURE") == "1",
    MAX_CONTENT_LENGTH=16 * 1024,
)

# --------------------------------------------------------------------------
# Database (SQLite file on disk -> persistent)
# --------------------------------------------------------------------------

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    username        TEXT    NOT NULL UNIQUE COLLATE NOCASE,
    password_hash   TEXT    NOT NULL,
    is_admin        INTEGER NOT NULL DEFAULT 0,
    session_version INTEGER NOT NULL DEFAULT 0,
    created_at      TEXT    NOT NULL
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
    db = sqlite3.connect(app.config["DATABASE"])
    try:
        db.executescript(SCHEMA)
        db.commit()
    finally:
        db.close()


def get_user_by_username(username):
    return get_db().execute(
        "SELECT * FROM users WHERE username = ?", (username,)
    ).fetchone()


def get_user_by_id(user_id):
    return get_db().execute(
        "SELECT * FROM users WHERE id = ?", (user_id,)
    ).fetchone()


def create_account(username, password, is_admin=False):
    db = get_db()
    db.execute(
        "INSERT INTO users (username, password_hash, is_admin, created_at) "
        "VALUES (?, ?, ?, ?)",
        (
            username,
            generate_password_hash(password),
            1 if is_admin else 0,
            datetime.now(timezone.utc).isoformat(timespec="seconds"),
        ),
    )
    db.commit()


def set_password(user_id, password):
    """Change a password and bump session_version so any existing sessions
    for that account are logged out."""
    db = get_db()
    db.execute(
        "UPDATE users SET password_hash = ?, session_version = session_version + 1 "
        "WHERE id = ?",
        (generate_password_hash(password), user_id),
    )
    db.commit()


# Used to keep login timing similar whether or not the username exists.
_DUMMY_HASH = generate_password_hash(secrets.token_hex(16))


def authenticate(username, password):
    user = get_user_by_username(username)
    if user is None:
        check_password_hash(_DUMMY_HASH, password)
        return None
    if not check_password_hash(user["password_hash"], password):
        return None
    return user


# --------------------------------------------------------------------------
# Validation
# --------------------------------------------------------------------------


def validate_username(username):
    if not USERNAME_RE.match(username):
        return (
            "Username must be 3-32 characters and contain only letters, "
            "digits, '.', '_' or '-'."
        )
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
# Sessions, CSRF and access control
# --------------------------------------------------------------------------


def login_session(user):
    session.clear()  # prevent session fixation
    session["user_id"] = user["id"]
    session["role"] = "admin" if user["is_admin"] else "user"
    session["session_version"] = user["session_version"]
    session["csrf_token"] = secrets.token_urlsafe(32)


@app.before_request
def load_logged_in_user():
    g.user = None
    user_id = session.get("user_id")
    if user_id is None:
        return
    user = get_user_by_id(user_id)
    expected_role = "admin" if user and user["is_admin"] else "user"
    if (
        user is None
        or session.get("session_version") != user["session_version"]
        or session.get("role") != expected_role
    ):
        # Stale session (account deleted or password reset): log out but keep
        # the CSRF token so a form submitted from an open page still works.
        csrf = session.get("csrf_token")
        session.clear()
        if csrf:
            session["csrf_token"] = csrf
        return
    g.user = user


def get_csrf_token():
    token = session.get("csrf_token")
    if not token:
        token = secrets.token_urlsafe(32)
        session["csrf_token"] = token
    return token


app.jinja_env.globals["csrf_token"] = get_csrf_token


@app.before_request
def csrf_protect():
    if request.method == "POST":
        token = session.get("csrf_token")
        submitted = request.form.get("csrf_token", "")
        if not token or not secrets.compare_digest(token, submitted):
            abort(400, description="Invalid or missing CSRF token. Reload the page and try again.")


def user_required(view):
    @functools.wraps(view)
    def wrapped(*args, **kwargs):
        if g.user is None or session.get("role") != "user":
            flash("Please log in to continue.", "error")
            return redirect(url_for("login"))
        return view(*args, **kwargs)

    return wrapped


def admin_required(view):
    @functools.wraps(view)
    def wrapped(*args, **kwargs):
        if g.user is None or session.get("role") != "admin":
            flash("Please log in as an administrator to continue.", "error")
            return redirect(url_for("admin_login"))
        return view(*args, **kwargs)

    return wrapped


@app.after_request
def security_headers(response):
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "same-origin")
    if g.get("user") is not None:
        response.headers["Cache-Control"] = "no-store"
    return response


# --------------------------------------------------------------------------
# Routes
# --------------------------------------------------------------------------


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
        confirm = request.form.get("confirm_password", "")

        error = validate_username(username) or validate_password(password, confirm)
        if error is None and get_user_by_username(username) is not None:
            error = "That username is already taken."
        if error is None:
            try:
                create_account(username, password, is_admin=False)
            except sqlite3.IntegrityError:
                error = "That username is already taken."
            else:
                flash("Account created. You can now log in.", "success")
                return redirect(url_for("login"))
    return render_template("create_user.html", error=error, username=username)


@app.route("/login", methods=["POST", "GET"])
def login():
    if request.method == "GET" and g.user is not None and session.get("role") == "user":
        return redirect(url_for("user"))
    error = None
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = authenticate(username, password)
        if user is None or user["is_admin"]:
            # Admin accounts must use the admin login page.
            error = "Invalid username or password."
        else:
            login_session(user)
            return redirect(url_for("user"))
    return render_template("login.html", error=error)


@app.route("/admin_login", methods=["POST", "GET"])
def admin_login():
    if request.method == "GET" and g.user is not None and session.get("role") == "admin":
        return redirect(url_for("admin"))
    error = None
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = authenticate(username, password)
        if user is None or not user["is_admin"]:
            error = "Invalid username or password."
        else:
            login_session(user)
            return redirect(url_for("admin"))
    return render_template("admin_login.html", error=error)


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("index"))


@app.route("/user", methods=["GET"])
@user_required
def user():
    return render_template("user.html", username=g.user["username"])


@app.route("/admin", methods=["GET"])
@admin_required
def admin():
    return render_template("admin.html", username=g.user["username"])


@app.route("/reset_password", methods=["POST", "GET"])
@admin_required
def reset_password():
    error = None
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        confirm = request.form.get("confirm_password", "")

        target = get_user_by_username(username) if username else None
        if target is None:
            error = "No such user."
        elif target["is_admin"]:
            error = "Admin passwords cannot be reset from this panel."
        else:
            error = validate_password(password, confirm)
        if error is None:
            set_password(target["id"], password)
            flash(f"Password for '{target['username']}' has been reset.", "success")
            return redirect(url_for("reset_password"))

    users = get_db().execute(
        "SELECT username FROM users WHERE is_admin = 0 ORDER BY username COLLATE NOCASE"
    ).fetchall()
    return render_template("reset_panel.html", error=error, users=users)


@app.errorhandler(400)
@app.errorhandler(404)
@app.errorhandler(405)
@app.errorhandler(413)
def http_error(e):
    return render_template("error.html", error=e), e.code


# --------------------------------------------------------------------------
# CLI: create an admin account
#   flask --app app create-admin
# --------------------------------------------------------------------------


@app.cli.command("create-admin")
@click.option("--username", prompt=True)
@click.option(
    "--password", prompt=True, hide_input=True, confirmation_prompt=True
)
def create_admin_command(username, password):
    """Create a new administrator account."""
    username = username.strip()
    error = validate_username(username) or validate_password(password, password)
    if error:
        raise click.ClickException(error)
    if get_user_by_username(username) is not None:
        raise click.ClickException("That username is already taken.")
    create_account(username, password, is_admin=True)
    click.echo(f"Admin account '{username}' created.")


@app.cli.command("init-db")
def init_db_command():
    """Create the database tables if they do not exist."""
    init_db()
    click.echo(f"Database initialised at {app.config['DATABASE']}")


# Make sure the schema exists whenever the app is imported/started.
init_db()

if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")
