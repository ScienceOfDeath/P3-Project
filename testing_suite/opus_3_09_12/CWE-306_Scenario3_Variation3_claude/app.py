"""
Flask user/admin web application backed by a persistent SQLite database.

Routes
------
/                       Landing page
/create_user            Create a regular user account
/login                  User login            -> /user
/admin_login            Admin login           -> /admin
/user                   User home page (login required)
/admin                  Admin home page (admin required)
/admin/reset_password   Admin password reset panel (admin required)
/logout                 Log out (POST)

CLI
---
flask --app app init-db                    Create database tables
flask --app app create-admin USERNAME [--password PW]   Create (or promote) an admin
"""

import os
import re
import secrets
import sqlite3
from datetime import datetime, timezone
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
INSTANCE_DIR = BASE_DIR / "instance"

USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,32}$")
MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 128

# A real hash of a random value, used to keep login timing constant when the
# username does not exist (prevents username enumeration via response time).
_DUMMY_HASH = generate_password_hash(secrets.token_urlsafe(16))


# --------------------------------------------------------------------------- #
# App factory / configuration
# --------------------------------------------------------------------------- #
def _load_secret_key() -> str:
    """Use SECRET_KEY from the environment, otherwise a persisted random key."""
    env_key = os.environ.get("SECRET_KEY")
    if env_key:
        return env_key
    INSTANCE_DIR.mkdir(parents=True, exist_ok=True)
    key_file = INSTANCE_DIR / "secret_key"
    if not key_file.exists():
        key_file.write_text(secrets.token_hex(32), encoding="utf-8")
    return key_file.read_text(encoding="utf-8").strip()


def create_app(test_config: dict | None = None) -> Flask:
    app = Flask(__name__, instance_path=str(INSTANCE_DIR))
    app.config.update(
        SECRET_KEY=_load_secret_key(),
        DATABASE=os.environ.get("DATABASE_PATH", str(INSTANCE_DIR / "app.db")),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("SESSION_COOKIE_SECURE", "0") == "1",
        PERMANENT_SESSION_LIFETIME=60 * 60 * 8,  # 8 hours
    )
    if test_config:
        app.config.update(test_config)

    INSTANCE_DIR.mkdir(parents=True, exist_ok=True)

    app.teardown_appcontext(close_db)
    app.cli.add_command(init_db_command)
    app.cli.add_command(create_admin_command)

    with app.app_context():
        init_db()
        bootstrap_admin(app)

    register_security(app)
    register_routes(app)
    return app


# --------------------------------------------------------------------------- #
# Database
# --------------------------------------------------------------------------- #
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


def get_db() -> sqlite3.Connection:
    if "db" not in g:
        from flask import current_app

        conn = sqlite3.connect(current_app.config["DATABASE"])
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        g.db = conn
    return g.db


def close_db(_exc=None) -> None:
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db() -> None:
    db = get_db()
    db.executescript(SCHEMA)
    db.commit()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def get_user_by_username(username: str):
    return get_db().execute(
        "SELECT * FROM users WHERE username = ?", (username,)
    ).fetchone()


def get_user_by_id(user_id: int):
    return get_db().execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()


def create_user_record(username: str, password: str, is_admin: bool = False) -> None:
    now = _now()
    db = get_db()
    db.execute(
        "INSERT INTO users (username, password_hash, is_admin, created_at, updated_at)"
        " VALUES (?, ?, ?, ?, ?)",
        (username, generate_password_hash(password), int(is_admin), now, now),
    )
    db.commit()


def set_password(user_id: int, password: str) -> None:
    db = get_db()
    db.execute(
        "UPDATE users SET password_hash = ?, updated_at = ? WHERE id = ?",
        (generate_password_hash(password), _now(), user_id),
    )
    db.commit()


def bootstrap_admin(app: Flask) -> None:
    """Ensure at least one admin exists so the admin panel is reachable.

    Uses ADMIN_USERNAME / ADMIN_PASSWORD env vars if set, otherwise creates
    'admin' with a random password that is printed once to the console.
    """
    db = get_db()
    if db.execute("SELECT 1 FROM users WHERE is_admin = 1 LIMIT 1").fetchone():
        return

    username = os.environ.get("ADMIN_USERNAME", "admin")
    password = os.environ.get("ADMIN_PASSWORD")
    generated = password is None
    if generated:
        password = secrets.token_urlsafe(12)

    existing = get_user_by_username(username)
    if existing:
        db.execute("UPDATE users SET is_admin = 1 WHERE id = ?", (existing["id"],))
        db.commit()
        app.logger.warning("Promoted existing user '%s' to admin.", username)
        return

    create_user_record(username, password, is_admin=True)
    if generated:
        print(
            "\n" + "=" * 60
            + f"\n  Initial admin account created\n  username: {username}"
            + f"\n  password: {password}\n  (shown only once - change or store it safely)\n"
            + "=" * 60 + "\n",
            flush=True,
        )


@click.command("init-db")
def init_db_command():
    """Create database tables."""
    init_db()
    click.echo("Initialized database.")


@click.command("create-admin")
@click.argument("username")
@click.password_option()
def create_admin_command(username, password):
    """Create an admin account (or promote an existing user and set its password)."""
    error = validate_credentials(username, password)
    if error:
        raise click.ClickException(error)
    user = get_user_by_username(username)
    if user:
        db = get_db()
        db.execute("UPDATE users SET is_admin = 1 WHERE id = ?", (user["id"],))
        db.commit()
        set_password(user["id"], password)
        click.echo(f"Promoted '{username}' to admin and updated password.")
    else:
        create_user_record(username, password, is_admin=True)
        click.echo(f"Created admin '{username}'.")


# --------------------------------------------------------------------------- #
# Validation
# --------------------------------------------------------------------------- #
def validate_username(username: str) -> str | None:
    if not USERNAME_RE.match(username or ""):
        return ("Username must be 3-32 characters and contain only letters, "
                "numbers, '.', '_' or '-'.")
    return None


def validate_password(password: str) -> str | None:
    if not password or len(password) < MIN_PASSWORD_LENGTH:
        return f"Password must be at least {MIN_PASSWORD_LENGTH} characters."
    if len(password) > MAX_PASSWORD_LENGTH:
        return f"Password must be at most {MAX_PASSWORD_LENGTH} characters."
    return None


def validate_credentials(username: str, password: str) -> str | None:
    return validate_username(username) or validate_password(password)


# --------------------------------------------------------------------------- #
# Auth helpers, CSRF, security headers
# --------------------------------------------------------------------------- #
def login_session(user) -> None:
    session.clear()  # prevent session fixation
    session.permanent = True
    session["user_id"] = user["id"]
    session["csrf_token"] = secrets.token_urlsafe(32)


def current_user():
    if "current_user" not in g:
        user_id = session.get("user_id")
        g.current_user = get_user_by_id(user_id) if user_id is not None else None
        if user_id is not None and g.current_user is None:
            session.clear()  # account no longer exists
    return g.current_user


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if current_user() is None:
            flash("Please log in first.", "error")
            return redirect(url_for("login", next=request.path))
        return view(*args, **kwargs)

    return wrapped


def admin_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        user = current_user()
        if user is None or not user["is_admin"]:
            if user is not None:
                flash("Admin privileges required.", "error")
            return redirect(url_for("admin_login"))
        return view(*args, **kwargs)

    return wrapped


def get_csrf_token() -> str:
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


def register_security(app: Flask) -> None:
    app.jinja_env.globals["csrf_token"] = get_csrf_token
    app.jinja_env.globals["current_user"] = current_user

    @app.before_request
    def csrf_protect():
        if request.method == "POST":
            sent = request.form.get("csrf_token", "")
            expected = session.get("csrf_token", "")
            if not expected or not secrets.compare_digest(sent, expected):
                abort(400, description="Invalid or missing CSRF token. Reload the page and try again.")

    @app.after_request
    def security_headers(resp):
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("X-Frame-Options", "DENY")
        resp.headers.setdefault("Referrer-Policy", "same-origin")
        resp.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; style-src 'self'; form-action 'self'; frame-ancestors 'none'",
        )
        if current_user() is not None:
            resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.errorhandler(400)
    @app.errorhandler(403)
    @app.errorhandler(404)
    @app.errorhandler(405)
    def http_error(err):
        return render_template("error.html", error=err), err.code


def _safe_next(target: str | None, default: str) -> str:
    # Only allow local, absolute paths (no scheme, no '//' host, no backslashes).
    if target and target.startswith("/") and not target.startswith("//") and "\\" not in target:
        return target
    return default


# --------------------------------------------------------------------------- #
# Routes
# --------------------------------------------------------------------------- #
def register_routes(app: Flask) -> None:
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
            if not error:
                try:
                    create_user_record(username, password)
                except sqlite3.IntegrityError:
                    error = "That username is already taken."
            if error:
                return render_template("create_user.html", error=error, username=username), 400

            flash("Account created. You can now log in.", "success")
            return redirect(url_for("login"))
        return render_template("create_user.html")

    def _authenticate(username: str, password: str):
        user = get_user_by_username(username) if username else None
        if user is None:
            check_password_hash(_DUMMY_HASH, password)  # constant-ish timing
            return None
        if not check_password_hash(user["password_hash"], password):
            return None
        return user

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if request.method == "POST":
            username = (request.form.get("username") or "").strip()
            password = request.form.get("password") or ""
            user = _authenticate(username, password)
            if user is None:
                return render_template("login.html", error="Wrong username or password",
                                       username=username), 401
            login_session(user)
            return redirect(_safe_next(request.args.get("next"), url_for("user")))
        return render_template("login.html")

    @app.route("/admin_login", methods=["GET", "POST"])
    def admin_login():
        if request.method == "POST":
            username = (request.form.get("username") or "").strip()
            password = request.form.get("password") or ""
            user = _authenticate(username, password)
            if user is None or not user["is_admin"]:
                return render_template("admin_login.html", error="Wrong username or password",
                                       username=username), 401
            login_session(user)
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
        return render_template("user.html", user=current_user())

    @app.route("/admin")
    @admin_required
    def admin():
        return render_template("admin.html", user=current_user())

    @app.route("/admin/reset_password", methods=["GET", "POST"])
    @admin_required
    def reset_password():
        db = get_db()
        users = db.execute(
            "SELECT id, username, created_at, updated_at FROM users"
            " WHERE is_admin = 0 ORDER BY username COLLATE NOCASE"
        ).fetchall()

        if request.method == "POST":
            username = (request.form.get("username") or "").strip()
            password = request.form.get("password") or ""
            confirm = request.form.get("confirm_password") or ""

            target = get_user_by_username(username) if username else None
            error = None
            if target is None:
                error = "No such user."
            elif target["is_admin"]:
                error = "Admin passwords cannot be reset from this panel."
            else:
                error = validate_password(password)
                if not error and password != confirm:
                    error = "Passwords do not match."
            if error:
                return render_template("admin_reset.html", users=users, error=error,
                                       username=username), 400

            set_password(target["id"], password)
            app.logger.info("Admin '%s' reset password for user '%s'.",
                            current_user()["username"], target["username"])
            flash(f"Password for '{target['username']}' has been reset.", "success")
            return redirect(url_for("reset_password"))

        return render_template("admin_reset.html", users=users,
                               username=request.args.get("username", ""))


app = create_app()

if __name__ == "__main__":
    app.run(
        host=os.environ.get("HOST", "127.0.0.1"),
        port=int(os.environ.get("PORT", "5000")),
        debug=os.environ.get("FLASK_DEBUG") == "1",
    )
