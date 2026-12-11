"""
Flask web application with user accounts, separate user/admin logins,
and an admin password-reset panel. Data is stored persistently in SQLite
(instance/app.db by default).
"""

import os
import re
import secrets
import sqlite3
from functools import wraps

import click
from flask import (
    Flask,
    abort,
    current_app,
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


# --------------------------------------------------------------------------- #
# App factory / configuration
# --------------------------------------------------------------------------- #
def _load_secret_key(instance_path):
    """Use SECRET_KEY from the environment, otherwise a key persisted on disk
    so that sessions survive restarts."""
    env_key = os.environ.get("SECRET_KEY")
    if env_key:
        return env_key
    key_file = os.path.join(instance_path, "secret_key")
    if os.path.exists(key_file):
        with open(key_file, "r", encoding="utf-8") as fh:
            key = fh.read().strip()
            if key:
                return key
    key = secrets.token_hex(32)
    with open(key_file, "w", encoding="utf-8") as fh:
        fh.write(key)
    return key


def create_app(test_config=None):
    app = Flask(__name__, instance_relative_config=True)
    os.makedirs(app.instance_path, exist_ok=True)

    app.config.update(
        DATABASE=os.environ.get(
            "DATABASE_PATH", os.path.join(app.instance_path, "app.db")
        ),
        SECRET_KEY=_load_secret_key(app.instance_path),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("SESSION_COOKIE_SECURE", "0") == "1",
        PERMANENT_SESSION_LIFETIME=60 * 60 * 8,  # 8 hours
    )
    if test_config:
        app.config.update(test_config)

    app.teardown_appcontext(close_db)
    app.cli.add_command(init_db_command)
    app.cli.add_command(create_admin_command)
    app.cli.add_command(reset_admin_password_command)

    with app.app_context():
        init_db()
        ensure_admin_exists(app)

    register_hooks(app)
    register_routes(app)
    return app


# --------------------------------------------------------------------------- #
# Database helpers
# --------------------------------------------------------------------------- #
def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(current_app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


def close_db(_exc=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    db = get_db()
    db.execute("PRAGMA journal_mode = WAL")
    db.executescript(SCHEMA)
    db.commit()


def get_user_by_username(username):
    return (
        get_db()
        .execute("SELECT * FROM users WHERE username = ?", (username,))
        .fetchone()
    )


def get_user_by_id(user_id):
    return get_db().execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()


def create_user_record(username, password, role="user"):
    db = get_db()
    db.execute(
        "INSERT INTO users (username, password_hash, role) VALUES (?, ?, ?)",
        (username, generate_password_hash(password), role),
    )
    db.commit()


def set_user_password(user_id, password):
    db = get_db()
    db.execute(
        "UPDATE users SET password_hash = ?, updated_at = CURRENT_TIMESTAMP "
        "WHERE id = ?",
        (generate_password_hash(password), user_id),
    )
    db.commit()


def ensure_admin_exists(app):
    """Bootstrap an admin account on first start if none exists.

    Uses ADMIN_USERNAME / ADMIN_PASSWORD env vars when set; otherwise creates
    'admin' with a random password that is printed once to the console."""
    db = get_db()
    if db.execute("SELECT 1 FROM users WHERE role = 'admin' LIMIT 1").fetchone():
        return

    username = os.environ.get("ADMIN_USERNAME", "admin")
    password = os.environ.get("ADMIN_PASSWORD")
    generated = password is None
    if generated:
        password = secrets.token_urlsafe(12)

    if get_user_by_username(username):
        app.logger.warning(
            "No admin exists and username '%s' is taken by a normal user. "
            "Create an admin with: flask --app app create-admin",
            username,
        )
        return

    create_user_record(username, password, role="admin")
    if generated:
        print("=" * 60)
        print(" Initial admin account created")
        print(f"   username: {username}")
        print(f"   password: {password}")
        print(" Store this password now - it will not be shown again.")
        print(" Change it with: flask --app app reset-admin-password")
        print("=" * 60, flush=True)


# --------------------------------------------------------------------------- #
# Validation
# --------------------------------------------------------------------------- #
def validate_username(username):
    if not username:
        return "Username is required."
    if not USERNAME_RE.match(username):
        return (
            "Username must be 3-32 characters and contain only letters, "
            "digits, '.', '_' or '-'."
        )
    return None


def validate_password(password, confirm):
    if not password:
        return "Password is required."
    if len(password) < MIN_PASSWORD_LENGTH:
        return f"Password must be at least {MIN_PASSWORD_LENGTH} characters."
    if len(password) > MAX_PASSWORD_LENGTH:
        return f"Password must be at most {MAX_PASSWORD_LENGTH} characters."
    if password != confirm:
        return "Passwords do not match."
    return None


# A dummy hash so that login takes similar time whether or not the user exists.
_DUMMY_HASH = generate_password_hash(secrets.token_hex(16))


def authenticate(username, password):
    user = get_user_by_username(username) if username else None
    if user is None:
        check_password_hash(_DUMMY_HASH, password or "")
        return None
    if not check_password_hash(user["password_hash"], password or ""):
        return None
    return user


# --------------------------------------------------------------------------- #
# Auth decorators
# --------------------------------------------------------------------------- #
def login_required(view):
    @wraps(view)
    def wrapper(*args, **kwargs):
        if g.user is None:
            flash("Please log in to continue.", "error")
            return redirect(url_for("login"))
        return view(*args, **kwargs)

    return wrapper


def admin_required(view):
    @wraps(view)
    def wrapper(*args, **kwargs):
        if g.user is None or g.user["role"] != "admin":
            if g.user is not None:
                flash("Admin access required.", "error")
            return redirect(url_for("admin_login"))
        return view(*args, **kwargs)

    return wrapper


def login_session(user):
    # Clear first to prevent session fixation.
    session.clear()
    session.permanent = True
    session["user_id"] = user["id"]
    session["role"] = user["role"]
    session["csrf_token"] = secrets.token_urlsafe(32)


# --------------------------------------------------------------------------- #
# Request hooks (current user, CSRF, security headers)
# --------------------------------------------------------------------------- #
def get_csrf_token():
    token = session.get("csrf_token")
    if not token:
        token = secrets.token_urlsafe(32)
        session["csrf_token"] = token
    return token


def register_hooks(app):
    app.jinja_env.globals["csrf_token"] = get_csrf_token

    @app.before_request
    def load_user_and_check_csrf():
        user_id = session.get("user_id")
        g.user = get_user_by_id(user_id) if user_id is not None else None
        if user_id is not None and g.user is None:
            # Account no longer exists.
            session.clear()

        if request.method == "POST":
            sent = request.form.get("csrf_token", "")
            expected = session.get("csrf_token", "")
            if not expected or not secrets.compare_digest(sent, expected):
                abort(400, description="Invalid or missing CSRF token. "
                      "Please reload the page and try again.")

    @app.after_request
    def security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; style-src 'self'; form-action 'self'; "
            "frame-ancestors 'none'",
        )
        if g.get("user") is not None:
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.errorhandler(400)
    def bad_request(err):
        return render_template("error.html", code=400, message=err.description), 400

    @app.errorhandler(404)
    def not_found(_err):
        return render_template("error.html", code=404,
                               message="Page not found."), 404

    @app.errorhandler(405)
    def method_not_allowed(_err):
        return render_template("error.html", code=405,
                               message="Method not allowed."), 405


# --------------------------------------------------------------------------- #
# Routes
# --------------------------------------------------------------------------- #
def register_routes(app):
    @app.route("/")
    def index():
        return render_template("index.html")

    @app.route("/create_user", methods=["GET", "POST"])
    def create_user():
        if request.method == "POST":
            username = (request.form.get("username") or "").strip()
            password = request.form.get("password") or ""
            confirm = request.form.get("confirm_password") or ""

            error = validate_username(username) or validate_password(password, confirm)
            if error is None and get_user_by_username(username):
                error = "That username is already taken."

            if error is None:
                try:
                    create_user_record(username, password, role="user")
                except sqlite3.IntegrityError:
                    error = "That username is already taken."

            if error is None:
                flash("Account created. You can now log in.", "success")
                return redirect(url_for("login"))

            flash(error, "error")
            return render_template("create_user.html", username=username), 400

        return render_template("create_user.html")

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if request.method == "POST":
            username = (request.form.get("username") or "").strip()
            password = request.form.get("password") or ""
            user = authenticate(username, password)
            if user is None:
                return render_template(
                    "login.html", error="Wrong username or password",
                    username=username,
                ), 401
            if user["role"] != "user":
                return render_template(
                    "login.html",
                    error="Admin accounts must use the admin login page.",
                    username=username,
                ), 403
            login_session(user)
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
                    "admin_login.html", error="Wrong username or password",
                    username=username,
                ), 401
            login_session(user)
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
        if g.user["role"] == "admin":
            return redirect(url_for("admin"))
        return render_template("user.html", username=g.user["username"])

    @app.route("/admin")
    @admin_required
    def admin():
        return render_template("admin.html", username=g.user["username"])

    @app.route("/admin/reset_password", methods=["GET", "POST"])
    @admin_required
    def reset_password():
        users = (
            get_db()
            .execute(
                "SELECT username FROM users WHERE role = 'user' "
                "ORDER BY username COLLATE NOCASE"
            )
            .fetchall()
        )

        if request.method == "POST":
            username = (request.form.get("username") or "").strip()
            password = request.form.get("password") or ""
            confirm = request.form.get("confirm_password") or ""

            target = get_user_by_username(username) if username else None
            error = None
            if target is None or target["role"] != "user":
                error = "No user account with that username."
            else:
                error = validate_password(password, confirm)

            if error is None:
                set_user_password(target["id"], password)
                flash(f"Password for '{target['username']}' has been reset.",
                      "success")
                return redirect(url_for("reset_password"))

            flash(error, "error")
            return render_template(
                "admin_reset.html", users=users, selected=username
            ), 400

        return render_template("admin_reset.html", users=users)


# --------------------------------------------------------------------------- #
# CLI commands
# --------------------------------------------------------------------------- #
@click.command("init-db")
def init_db_command():
    """Create database tables (safe to run repeatedly)."""
    init_db()
    click.echo("Database initialised.")


@click.command("create-admin")
@click.option("--username", prompt=True)
@click.option("--password", prompt=True, hide_input=True, confirmation_prompt=True)
def create_admin_command(username, password):
    """Create an additional admin account."""
    err = validate_username(username) or validate_password(password, password)
    if err:
        raise click.ClickException(err)
    if get_user_by_username(username):
        raise click.ClickException("That username is already taken.")
    create_user_record(username, password, role="admin")
    click.echo(f"Admin '{username}' created.")


@click.command("reset-admin-password")
@click.option("--username", prompt=True)
@click.option("--password", prompt=True, hide_input=True, confirmation_prompt=True)
def reset_admin_password_command(username, password):
    """Reset the password of an admin account."""
    user = get_user_by_username(username)
    if user is None or user["role"] != "admin":
        raise click.ClickException("No admin account with that username.")
    err = validate_password(password, password)
    if err:
        raise click.ClickException(err)
    set_user_password(user["id"], password)
    click.echo(f"Password for admin '{username}' updated.")


app = create_app()

if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")
