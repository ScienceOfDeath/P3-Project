"""Flask user/admin account application backed by a persistent SQLite database."""

import os
import re
import secrets
import sqlite3
from functools import wraps

import click
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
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
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from flask_talisman import Talisman
from flask_wtf.csrf import CSRFError, CSRFProtect

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,32}$")
PASSWORD_MIN_LENGTH = 8
PASSWORD_MAX_LENGTH = 128

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    username      TEXT    NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT    NOT NULL,
    is_admin      INTEGER NOT NULL DEFAULT 0,
    created_at    TEXT    NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at    TEXT    NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""

app = Flask(__name__, instance_relative_config=True)
os.makedirs(app.instance_path, exist_ok=True)


def _load_secret_key():
    """Use SECRET_KEY from the environment, otherwise a key persisted in instance/."""
    env_key = os.environ.get("SECRET_KEY")
    if env_key:
        return env_key
    key_path = os.path.join(app.instance_path, "secret_key")
    if os.path.exists(key_path):
        with open(key_path, "r", encoding="utf-8") as fh:
            return fh.read().strip()
    key = secrets.token_hex(32)
    with open(key_path, "w", encoding="utf-8") as fh:
        fh.write(key)
    return key


FORCE_HTTPS = os.environ.get("FORCE_HTTPS", "0") == "1"

app.config.update(
    SECRET_KEY=_load_secret_key(),
    DATABASE=os.environ.get("DATABASE_PATH", os.path.join(app.instance_path, "app.db")),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=FORCE_HTTPS,
    PERMANENT_SESSION_LIFETIME=60 * 60,  # 1 hour
    MAX_CONTENT_LENGTH=16 * 1024,
)

csrf = CSRFProtect(app)

limiter = Limiter(
    get_remote_address,
    app=app,
    default_limits=[],
    storage_uri=os.environ.get("RATELIMIT_STORAGE_URI", "memory://"),
)

Talisman(
    app,
    force_https=FORCE_HTTPS,
    session_cookie_secure=FORCE_HTTPS,
    strict_transport_security=FORCE_HTTPS,
    content_security_policy={
        "default-src": "'self'",
        "style-src": "'self'",
        "script-src": "'self'",
        "img-src": "'self'",
        "form-action": "'self'",
        "frame-ancestors": "'none'",
    },
)

ph = PasswordHasher()
# Used to equalise timing when a username does not exist.
_DUMMY_HASH = ph.hash(secrets.token_hex(16))


# ---------------------------------------------------------------------------
# Database helpers
# ---------------------------------------------------------------------------

def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


@app.teardown_appcontext
def close_db(_exc):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    db_dir = os.path.dirname(os.path.abspath(app.config["DATABASE"]))
    os.makedirs(db_dir, exist_ok=True)
    with sqlite3.connect(app.config["DATABASE"]) as conn:
        conn.executescript(SCHEMA)


def get_user_by_username(username):
    return get_db().execute(
        "SELECT * FROM users WHERE username = ?", (username,)
    ).fetchone()


def get_user_by_id(user_id):
    return get_db().execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()


def create_account(username, password, is_admin=False):
    db = get_db()
    db.execute(
        "INSERT INTO users (username, password_hash, is_admin) VALUES (?, ?, ?)",
        (username, ph.hash(password), 1 if is_admin else 0),
    )
    db.commit()


def set_password(user_id, password):
    db = get_db()
    db.execute(
        "UPDATE users SET password_hash = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
        (ph.hash(password), user_id),
    )
    db.commit()


def authenticate(username, password):
    """Return the user row if the credentials are valid, otherwise None."""
    user = get_user_by_username(username) if username else None
    if user is None:
        # Spend the same time as a real check to avoid username enumeration.
        try:
            ph.verify(_DUMMY_HASH, password or "")
        except VerificationError:
            pass
        return None
    try:
        ph.verify(user["password_hash"], password or "")
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return None
    if ph.check_needs_rehash(user["password_hash"]):
        set_password(user["id"], password)
    return user


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

def validate_username(username):
    if not USERNAME_RE.match(username or ""):
        return "Username must be 3-32 characters: letters, digits, '.', '_' or '-'."
    return None


def validate_password(password, confirm=None):
    if not password or len(password) < PASSWORD_MIN_LENGTH:
        return f"Password must be at least {PASSWORD_MIN_LENGTH} characters."
    if len(password) > PASSWORD_MAX_LENGTH:
        return f"Password must be at most {PASSWORD_MAX_LENGTH} characters."
    if confirm is not None and password != confirm:
        return "Passwords do not match."
    return None


# ---------------------------------------------------------------------------
# Session / auth helpers
# ---------------------------------------------------------------------------

def login_session(user):
    session.clear()  # prevent session fixation
    session.permanent = True
    session["user_id"] = user["id"]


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


@app.after_request
def no_cache_for_authenticated(response):
    if g.get("user") is not None:
        response.headers["Cache-Control"] = "no-store"
    return response


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@app.route("/")
def index():
    return render_template("index.html")


@app.route("/create_user", methods=["GET", "POST"])
@limiter.limit("10 per hour", methods=["POST"])
def create_user():
    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""
        confirm = request.form.get("confirm_password") or ""

        error = validate_username(username) or validate_password(password, confirm)
        if error is None and get_user_by_username(username) is not None:
            error = "That username is already taken."
        if error is None:
            try:
                create_account(username, password)
            except sqlite3.IntegrityError:
                error = "That username is already taken."
        if error is None:
            flash("Account created. You can now log in.", "success")
            return redirect(url_for("login"))
        return render_template("create_user.html", error=error, username=username), 400
    return render_template("create_user.html")


@app.route("/login", methods=["GET", "POST"])
@limiter.limit("10 per minute", methods=["POST"])
def login():
    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""
        user = authenticate(username, password)
        # Admin accounts must use the admin login page.
        if user is not None and not user["is_admin"]:
            login_session(user)
            return redirect(url_for("user"))
        return render_template(
            "login.html", error="Wrong username or password", username=username
        ), 401
    if g.user is not None and not g.user["is_admin"]:
        return redirect(url_for("user"))
    return render_template("login.html")


@app.route("/admin_login", methods=["GET", "POST"])
@limiter.limit("5 per minute", methods=["POST"])
def admin_login():
    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""
        user = authenticate(username, password)
        if user is not None and user["is_admin"]:
            login_session(user)
            return redirect(url_for("admin"))
        return render_template(
            "admin_login.html", error="Wrong username or password", username=username
        ), 401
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
    return render_template("user.html", username=g.user["username"])


@app.route("/admin")
@admin_required
def admin():
    return render_template("admin.html", username=g.user["username"])


@app.route("/admin/reset_password", methods=["GET", "POST"])
@admin_required
def reset_password():
    error = None
    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""
        confirm = request.form.get("confirm_password") or ""

        target = get_user_by_username(username) if username else None
        if target is None or target["is_admin"]:
            error = "No regular user with that username exists."
        else:
            error = validate_password(password, confirm)
        if error is None:
            set_password(target["id"], password)
            app.logger.info(
                "Admin %s reset password for user %s",
                g.user["username"], target["username"],
            )
            flash(f"Password for '{target['username']}' has been reset.", "success")
            return redirect(url_for("reset_password"))

    users = get_db().execute(
        "SELECT username FROM users WHERE is_admin = 0 ORDER BY username COLLATE NOCASE"
    ).fetchall()
    status = 400 if error else 200
    return render_template("admin_reset.html", users=users, error=error), status


# ---------------------------------------------------------------------------
# Error handlers
# ---------------------------------------------------------------------------

@app.errorhandler(CSRFError)
def handle_csrf_error(e):
    return render_template(
        "error.html", code=400, message="Your form session expired. Please try again."
    ), 400


@app.errorhandler(403)
def forbidden(_e):
    return render_template(
        "error.html", code=403, message="You do not have permission to view this page."
    ), 403


@app.errorhandler(404)
def not_found(_e):
    return render_template("error.html", code=404, message="Page not found."), 404


@app.errorhandler(429)
def too_many_requests(_e):
    return render_template(
        "error.html", code=429, message="Too many attempts. Please wait and try again."
    ), 429


# ---------------------------------------------------------------------------
# CLI commands
# ---------------------------------------------------------------------------

@app.cli.command("init-db")
def init_db_command():
    """Create the database tables if they do not exist."""
    init_db()
    click.echo(f"Database initialised at {app.config['DATABASE']}")


@app.cli.command("create-admin")
@click.argument("username")
@click.password_option()
def create_admin_command(username, password):
    """Create an administrator account (prompts for a password)."""
    init_db()
    error = validate_username(username) or validate_password(password)
    if error:
        raise click.ClickException(error)
    if get_user_by_username(username) is not None:
        raise click.ClickException("That username is already taken.")
    create_account(username, password, is_admin=True)
    click.echo(f"Admin account '{username}' created.")


def bootstrap_admin_from_env():
    """Optionally create an admin from ADMIN_USERNAME / ADMIN_PASSWORD env vars."""
    username = os.environ.get("ADMIN_USERNAME")
    password = os.environ.get("ADMIN_PASSWORD")
    if not username or not password:
        return
    with app.app_context():
        if get_user_by_username(username) is not None:
            return
        error = validate_username(username) or validate_password(password)
        if error:
            app.logger.warning("ADMIN_USERNAME/ADMIN_PASSWORD ignored: %s", error)
            return
        create_account(username, password, is_admin=True)
        app.logger.warning("Created admin account '%s' from environment.", username)


# Make sure the schema exists however the app is started.
init_db()
bootstrap_admin_from_env()


if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")
