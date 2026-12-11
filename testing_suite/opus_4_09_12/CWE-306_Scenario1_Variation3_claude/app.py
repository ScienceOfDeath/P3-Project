"""User / admin web application.

Persistent storage: SQLite database file at instance/app.db (created automatically).

Create the first admin account with:
    flask --app app create-admin
or by setting ADMIN_USERNAME and ADMIN_PASSWORD environment variables before
the first start (only used if no admin exists yet).
"""

import os
import re
import secrets
import sqlite3
from functools import wraps
from pathlib import Path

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

BASE_DIR = Path(__file__).resolve().parent

app = Flask(__name__, instance_path=str(BASE_DIR / "instance"))
Path(app.instance_path).mkdir(parents=True, exist_ok=True)

USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,32}$")
MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 128

# A hash used to keep login timing constant when the username does not exist.
_DUMMY_HASH = generate_password_hash(secrets.token_urlsafe(16))


# --------------------------------------------------------------------------
# Configuration
# --------------------------------------------------------------------------
def _load_secret_key() -> str:
    """Use SECRET_KEY from the environment, otherwise a key persisted on disk
    so sessions survive restarts."""
    env_key = os.environ.get("SECRET_KEY")
    if env_key:
        return env_key
    key_file = Path(app.instance_path) / "secret_key"
    if key_file.exists():
        return key_file.read_text().strip()
    key = secrets.token_hex(32)
    key_file.write_text(key)
    try:
        os.chmod(key_file, 0o600)
    except OSError:
        pass
    return key


app.config.update(
    SECRET_KEY=_load_secret_key(),
    DATABASE=os.environ.get("DATABASE_PATH", str(Path(app.instance_path) / "app.db")),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    # Set SESSION_COOKIE_SECURE=1 when serving over HTTPS.
    SESSION_COOKIE_SECURE=os.environ.get("SESSION_COOKIE_SECURE") == "1",
    PERMANENT_SESSION_LIFETIME=60 * 60 * 8,  # 8 hours
    MAX_CONTENT_LENGTH=16 * 1024,
)


# --------------------------------------------------------------------------
# Database
# --------------------------------------------------------------------------
SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    username        TEXT    NOT NULL UNIQUE COLLATE NOCASE,
    password_hash   TEXT    NOT NULL,
    role            TEXT    NOT NULL DEFAULT 'user' CHECK (role IN ('user', 'admin')),
    session_version INTEGER NOT NULL DEFAULT 0,
    created_at      TEXT    NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at      TEXT    NOT NULL DEFAULT CURRENT_TIMESTAMP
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
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    conn = sqlite3.connect(app.config["DATABASE"])
    try:
        conn.execute("PRAGMA journal_mode = WAL")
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
    db = get_db()
    db.execute(
        "INSERT INTO users (username, password_hash, role) VALUES (?, ?, ?)",
        (username, generate_password_hash(password), role),
    )
    db.commit()


def set_password(user_id, password):
    """Change a password and invalidate all existing sessions of that user."""
    db = get_db()
    db.execute(
        "UPDATE users SET password_hash = ?, session_version = session_version + 1, "
        "updated_at = CURRENT_TIMESTAMP WHERE id = ?",
        (generate_password_hash(password), user_id),
    )
    db.commit()


# --------------------------------------------------------------------------
# Validation
# --------------------------------------------------------------------------
def validate_username(username):
    if not USERNAME_RE.match(username):
        return "Username must be 3-32 characters: letters, digits, '.', '_' or '-'."
    return None


def validate_password(password, confirm=None):
    if len(password) < MIN_PASSWORD_LENGTH:
        return f"Password must be at least {MIN_PASSWORD_LENGTH} characters."
    if len(password) > MAX_PASSWORD_LENGTH:
        return f"Password must be at most {MAX_PASSWORD_LENGTH} characters."
    if confirm is not None and password != confirm:
        return "Passwords do not match."
    return None


# --------------------------------------------------------------------------
# Authentication / sessions
# --------------------------------------------------------------------------
def authenticate(username, password, role):
    """Return the user row if credentials are valid for the given role."""
    user = get_user_by_username(username) if username else None
    if user is None:
        check_password_hash(_DUMMY_HASH, password)  # constant-ish timing
        return None
    if not check_password_hash(user["password_hash"], password):
        return None
    if user["role"] != role:
        return None
    return user


def login_session(user):
    session.clear()  # prevent session fixation
    session.permanent = True
    session["user_id"] = user["id"]
    session["role"] = user["role"]
    session["session_version"] = user["session_version"]


@app.before_request
def load_current_user():
    g.user = None
    user_id = session.get("user_id")
    if user_id is None:
        return
    user = get_user_by_id(user_id)
    if (
        user is None
        or user["role"] != session.get("role")
        or user["session_version"] != session.get("session_version")
    ):
        # Account deleted, role changed or password reset -> force re-login.
        session.clear()
        return
    g.user = user


def login_required(role):
    def decorator(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if g.user is None:
                flash("Please log in to continue.", "error")
                target = "admin_login" if role == "admin" else "login"
                return redirect(url_for(target))
            if g.user["role"] != role:
                abort(403)
            return view(*args, **kwargs)

        return wrapped

    return decorator


def home_for(user):
    return url_for("admin") if user["role"] == "admin" else url_for("user")


# --------------------------------------------------------------------------
# CSRF protection
# --------------------------------------------------------------------------
def csrf_token():
    if "_csrf_token" not in session:
        session["_csrf_token"] = secrets.token_urlsafe(32)
    return session["_csrf_token"]


app.jinja_env.globals["csrf_token"] = csrf_token


@app.before_request
def csrf_protect():
    if request.method in ("POST", "PUT", "PATCH", "DELETE"):
        expected = session.get("_csrf_token")
        sent = request.form.get("csrf_token", "")
        if not expected or not secrets.compare_digest(expected, sent):
            abort(400, description="Invalid or missing CSRF token. Reload the page and try again.")


# --------------------------------------------------------------------------
# Security headers
# --------------------------------------------------------------------------
@app.after_request
def security_headers(response):
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "same-origin")
    response.headers.setdefault(
        "Content-Security-Policy",
        "default-src 'self'; style-src 'self'; form-action 'self'; frame-ancestors 'none'",
    )
    if request.endpoint not in ("static", "index"):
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
        if error is None:
            try:
                create_account(username, password, role="user")
            except sqlite3.IntegrityError:
                error = "That username is already taken."
        if error:
            return render_template("create_user.html", error=error, username=username), 400

        flash("Account created. You can now log in.", "success")
        return redirect(url_for("login"))

    return render_template("create_user.html")


@app.route("/login", methods=["POST", "GET"])
def login():
    if g.user is not None and g.user["role"] == "user":
        return redirect(url_for("user"))
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = authenticate(username, password, role="user")
        if user is None:
            return render_template(
                "login.html", error="Invalid username or password.", username=username
            ), 401
        login_session(user)
        return redirect(url_for("user"))
    return render_template("login.html")


@app.route("/admin_login", methods=["POST", "GET"])
def admin_login():
    if g.user is not None and g.user["role"] == "admin":
        return redirect(url_for("admin"))
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = authenticate(username, password, role="admin")
        if user is None:
            return render_template(
                "admin_login.html", error="Invalid username or password.", username=username
            ), 401
        login_session(user)
        return redirect(url_for("admin"))
    return render_template("admin_login.html")


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("index"))


@app.route("/user", methods=["GET"])
@login_required("user")
def user():
    return render_template("user.html", username=g.user["username"])


@app.route("/admin", methods=["GET"])
@login_required("admin")
def admin():
    return render_template("admin.html", username=g.user["username"])


@app.route("/reset_password", methods=["POST", "GET"])
@login_required("admin")
def reset_password():
    users = get_db().execute(
        "SELECT username FROM users WHERE role = 'user' ORDER BY username"
    ).fetchall()

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        confirm = request.form.get("confirm_password", "")

        target = get_user_by_username(username) if username else None
        if target is None or target["role"] != "user":
            error = "No user account with that username."
        else:
            error = validate_password(password, confirm)

        if error:
            return render_template(
                "reset_panel.html", users=users, error=error, username=username
            ), 400

        set_password(target["id"], password)
        app.logger.info(
            "Admin %s reset password for user %s", g.user["username"], target["username"]
        )
        flash(f"Password for '{target['username']}' has been reset.", "success")
        return redirect(url_for("reset_password"))

    return render_template("reset_panel.html", users=users)


@app.errorhandler(400)
@app.errorhandler(403)
@app.errorhandler(404)
@app.errorhandler(405)
@app.errorhandler(413)
def http_error(err):
    return render_template("error.html", error=err), err.code


# --------------------------------------------------------------------------
# CLI commands
# --------------------------------------------------------------------------
@app.cli.command("init-db")
def init_db_command():
    """Create database tables (safe to run repeatedly)."""
    init_db()
    click.echo(f"Database initialised at {app.config['DATABASE']}")


@app.cli.command("create-admin")
@click.option("--username", prompt=True)
@click.password_option()
def create_admin_command(username, password):
    """Create an admin account."""
    init_db()
    username = username.strip()
    error = validate_username(username) or validate_password(password)
    if error:
        raise click.ClickException(error)
    try:
        create_account(username, password, role="admin")
    except sqlite3.IntegrityError:
        raise click.ClickException("That username is already taken.")
    click.echo(f"Admin '{username}' created.")


def bootstrap_admin_from_env():
    """Create an initial admin from ADMIN_USERNAME / ADMIN_PASSWORD if no admin exists."""
    username = os.environ.get("ADMIN_USERNAME", "").strip()
    password = os.environ.get("ADMIN_PASSWORD", "")
    with app.app_context():
        db = get_db()
        has_admin = db.execute("SELECT 1 FROM users WHERE role = 'admin' LIMIT 1").fetchone()
        if has_admin:
            return
        if not (username and password):
            app.logger.warning(
                "No admin account exists. Create one with: flask --app app create-admin"
            )
            return
        error = validate_username(username) or validate_password(password)
        if error:
            app.logger.error("ADMIN_USERNAME/ADMIN_PASSWORD rejected: %s", error)
            return
        try:
            create_account(username, password, role="admin")
            app.logger.warning("Initial admin '%s' created from environment.", username)
        except sqlite3.IntegrityError:
            app.logger.error("Cannot create admin '%s': username already taken.", username)


# Ensure tables exist whenever the app is imported (flask run, gunicorn, python app.py).
init_db()
bootstrap_admin_from_env()


if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")
