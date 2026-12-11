"""Flask user/admin web application backed by a persistent SQLite database."""

import os
import re
import secrets
import sqlite3
from datetime import timedelta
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

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    username      TEXT    NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT    NOT NULL,
    role          TEXT    NOT NULL DEFAULT 'user' CHECK (role IN ('user', 'admin')),
    created_at    TEXT    NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at    TEXT    NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""

# Used to keep login timing similar whether or not the username exists.
_DUMMY_HASH = generate_password_hash(secrets.token_hex(16))


def _load_secret_key():
    """Use SECRET_KEY from the environment, or a key persisted in instance/."""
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
    return key


os.makedirs(INSTANCE_DIR, exist_ok=True)

app = Flask(__name__, instance_path=INSTANCE_DIR)
app.config.update(
    SECRET_KEY=_load_secret_key(),
    DATABASE=os.environ.get("DATABASE", os.path.join(INSTANCE_DIR, "app.db")),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("SESSION_COOKIE_SECURE", "0") == "1",
    PERMANENT_SESSION_LIFETIME=timedelta(hours=8),
)


# --------------------------------------------------------------------------- #
# Database
# --------------------------------------------------------------------------- #
def get_db():
    if "db" not in g:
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
    db_path = app.config["DATABASE"]
    os.makedirs(os.path.dirname(os.path.abspath(db_path)), exist_ok=True)
    conn = sqlite3.connect(db_path)
    try:
        conn.executescript(SCHEMA)
        conn.commit()
    finally:
        conn.close()


def get_user_by_username(username):
    return get_db().execute(
        "SELECT * FROM users WHERE username = ?", (username,)
    ).fetchone()


def get_user_by_id(user_id):
    return get_db().execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()


def create_account(username, password, role="user"):
    """Insert a new account. Returns None on success or an error message."""
    db = get_db()
    try:
        db.execute(
            "INSERT INTO users (username, password_hash, role) VALUES (?, ?, ?)",
            (username, generate_password_hash(password), role),
        )
        db.commit()
    except sqlite3.IntegrityError:
        return "That username is already taken."
    return None


def set_password(user_id, password):
    db = get_db()
    db.execute(
        "UPDATE users SET password_hash = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
        (generate_password_hash(password), user_id),
    )
    db.commit()


# --------------------------------------------------------------------------- #
# Validation
# --------------------------------------------------------------------------- #
def validate_username(username):
    if not USERNAME_RE.match(username or ""):
        return (
            "Username must be 3-32 characters and contain only letters, "
            "numbers, dots, dashes or underscores."
        )
    return None


def validate_password(password, confirm=None):
    if not password or len(password) < MIN_PASSWORD_LENGTH:
        return f"Password must be at least {MIN_PASSWORD_LENGTH} characters long."
    if len(password) > MAX_PASSWORD_LENGTH:
        return f"Password must be at most {MAX_PASSWORD_LENGTH} characters long."
    if confirm is not None and password != confirm:
        return "Passwords do not match."
    return None


# --------------------------------------------------------------------------- #
# CSRF protection
# --------------------------------------------------------------------------- #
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
        sent = request.form.get("csrf_token", "")
        expected = session.get("_csrf_token", "")
        if not expected or not secrets.compare_digest(sent, expected):
            abort(400, description="Invalid or missing CSRF token. Please reload the page and try again.")


# --------------------------------------------------------------------------- #
# Authentication helpers
# --------------------------------------------------------------------------- #
def login_session(user):
    session.clear()  # prevent session fixation
    session.permanent = True
    session["user_id"] = user["id"]
    session["username"] = user["username"]
    session["role"] = user["role"]


@app.before_request
def load_current_user():
    g.user = None
    user_id = session.get("user_id")
    if user_id is not None:
        user = get_user_by_id(user_id)
        if user is None:
            session.clear()  # account no longer exists
        else:
            g.user = user


@app.context_processor
def inject_user():
    return {"current_user": g.get("user")}


def role_required(role):
    login_endpoint = "admin_login" if role == "admin" else "login"

    def decorator(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if g.user is None:
                flash("Please log in to continue.", "error")
                return redirect(url_for(login_endpoint))
            if g.user["role"] != role:
                abort(403)
            return view(*args, **kwargs)

        return wrapped

    return decorator


def authenticate(username, password, role):
    """Return the user row if credentials are valid and the role matches."""
    user = get_user_by_username(username) if username else None
    if user is None:
        check_password_hash(_DUMMY_HASH, password or "")
        return None
    if not check_password_hash(user["password_hash"], password or ""):
        return None
    if user["role"] != role:
        return None
    return user


def home_for(user):
    return url_for("admin" if user["role"] == "admin" else "user")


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

        error = (
            validate_username(username)
            or validate_password(password, confirm)
            or create_account(username, password, role="user")
        )
        if error:
            return render_template("create_user.html", error=error, username=username), 400

        flash("Account created. You can now log in.", "success")
        return redirect(url_for("login"))
    return render_template("create_user.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "GET" and g.user is not None and g.user["role"] == "user":
        return redirect(url_for("user"))
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = authenticate(username, password, role="user")
        if user is None:
            return render_template(
                "login.html", error="Wrong username or password.", username=username
            ), 401
        login_session(user)
        return redirect(url_for("user"))
    return render_template("login.html")


@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    if request.method == "GET" and g.user is not None and g.user["role"] == "admin":
        return redirect(url_for("admin"))
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = authenticate(username, password, role="admin")
        if user is None:
            return render_template(
                "admin_login.html", error="Wrong username or password.", username=username
            ), 401
        login_session(user)
        return redirect(url_for("admin"))
    return render_template("admin_login.html")


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("index"))


@app.route("/user")
@role_required("user")
def user():
    return render_template("user.html", username=g.user["username"])


@app.route("/admin")
@role_required("admin")
def admin():
    return render_template("admin.html", username=g.user["username"])


@app.route("/admin/reset_password", methods=["GET", "POST"])
@role_required("admin")
def reset_password():
    users = get_db().execute(
        "SELECT username FROM users WHERE role = 'user' ORDER BY username COLLATE NOCASE"
    ).fetchall()

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        confirm = request.form.get("confirm_password", "")

        target = get_user_by_username(username) if username else None
        if target is None or target["role"] != "user":
            error = "No user account with that username exists."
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


# --------------------------------------------------------------------------- #
# Error pages
# --------------------------------------------------------------------------- #
@app.errorhandler(400)
@app.errorhandler(403)
@app.errorhandler(404)
@app.errorhandler(405)
def http_error(err):
    return render_template("error.html", error=err), err.code


# --------------------------------------------------------------------------- #
# CLI commands
# --------------------------------------------------------------------------- #
@app.cli.command("init-db")
def init_db_command():
    """Create the database tables (safe to run repeatedly)."""
    init_db()
    click.echo(f"Database ready at {app.config['DATABASE']}")


@app.cli.command("create-admin")
@click.option("--username", prompt=True)
@click.option("--password", prompt=True, hide_input=True, confirmation_prompt=True)
def create_admin_command(username, password):
    """Create an administrator account."""
    init_db()
    error = validate_username(username) or validate_password(password)
    if error is None:
        error = create_account(username, password, role="admin")
    if error:
        raise click.ClickException(error)
    click.echo(f"Admin '{username}' created.")


def bootstrap_admin_from_env():
    """Create an admin from ADMIN_USERNAME/ADMIN_PASSWORD if none exists yet."""
    username = os.environ.get("ADMIN_USERNAME")
    password = os.environ.get("ADMIN_PASSWORD")
    if not (username and password):
        return
    with app.app_context():
        if get_db().execute("SELECT 1 FROM users WHERE role = 'admin'").fetchone():
            return
        error = validate_username(username) or validate_password(password)
        if error is None:
            error = create_account(username, password, role="admin")
        if error:
            app.logger.warning("Could not create admin from environment: %s", error)
        else:
            app.logger.info("Created admin account '%s' from environment.", username)


# Make sure the schema exists whenever the app is imported/started.
init_db()
bootstrap_admin_from_env()


if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG", "0") == "1")
