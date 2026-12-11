"""
User / admin account web application.

Features
--------
* User registration (/create_user)
* Separate login pages for users (/login) and admins (/admin_login)
* User home page (/user) and admin home page (/admin)
* Admin password-reset panel for user accounts (/admin/reset_password)
* Persistent SQLite database stored on disk (instance/app.db)
* Salted password hashing, CSRF protection, session-fixation protection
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
    flash,
    g,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
INSTANCE_DIR = os.path.join(BASE_DIR, "instance")

USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,32}$")
MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 128

ROLE_USER = "user"
ROLE_ADMIN = "admin"


def _load_secret_key() -> str:
    """Use SECRET_KEY from the environment, or a key persisted on disk so
    sessions survive restarts."""
    env_key = os.environ.get("SECRET_KEY")
    if env_key:
        return env_key

    os.makedirs(INSTANCE_DIR, exist_ok=True)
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


def create_app(test_config: dict | None = None) -> Flask:
    app = Flask(__name__, instance_path=INSTANCE_DIR)
    os.makedirs(app.instance_path, exist_ok=True)

    app.config.update(
        SECRET_KEY=_load_secret_key(),
        DATABASE=os.environ.get(
            "DATABASE_PATH", os.path.join(app.instance_path, "app.db")
        ),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        # Set SESSION_COOKIE_SECURE=1 when serving over HTTPS.
        SESSION_COOKIE_SECURE=os.environ.get("SESSION_COOKIE_SECURE") == "1",
    )
    if test_config:
        app.config.update(test_config)

    app.teardown_appcontext(close_db)
    app.cli.add_command(init_db_command)
    app.cli.add_command(create_admin_command)

    register_security_hooks(app)
    register_routes(app)

    with app.app_context():
        init_db()
        ensure_initial_admin()

    return app


# ---------------------------------------------------------------------------
# Database
# ---------------------------------------------------------------------------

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


def get_db() -> sqlite3.Connection:
    from flask import current_app

    if "db" not in g:
        g.db = sqlite3.connect(current_app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


def close_db(_exc=None) -> None:
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db() -> None:
    db = get_db()
    db.executescript(SCHEMA)
    db.commit()


def get_user_by_username(username: str):
    return get_db().execute(
        "SELECT * FROM users WHERE username = ?", (username,)
    ).fetchone()


def get_user_by_id(user_id: int):
    return get_db().execute(
        "SELECT * FROM users WHERE id = ?", (user_id,)
    ).fetchone()


def create_account(username: str, password: str, role: str = ROLE_USER) -> None:
    """Insert a new account. Raises sqlite3.IntegrityError if the username exists."""
    db = get_db()
    db.execute(
        "INSERT INTO users (username, password_hash, role) VALUES (?, ?, ?)",
        (username, generate_password_hash(password), role),
    )
    db.commit()


def set_password(user_id: int, password: str) -> None:
    db = get_db()
    db.execute(
        "UPDATE users SET password_hash = ?, updated_at = CURRENT_TIMESTAMP "
        "WHERE id = ?",
        (generate_password_hash(password), user_id),
    )
    db.commit()


def ensure_initial_admin() -> None:
    """Make sure at least one admin exists so the admin panel is reachable.

    Uses ADMIN_USERNAME / ADMIN_PASSWORD from the environment if set,
    otherwise creates 'admin' with a random password printed once to the console.
    """
    db = get_db()
    if db.execute("SELECT 1 FROM users WHERE role = ?", (ROLE_ADMIN,)).fetchone():
        return

    username = os.environ.get("ADMIN_USERNAME", "admin")
    password = os.environ.get("ADMIN_PASSWORD")
    generated = password is None
    if generated:
        password = secrets.token_urlsafe(12)

    if get_user_by_username(username):
        print(
            f"[setup] Cannot create initial admin: username '{username}' is "
            "already taken. Use `flask --app app create-admin` instead."
        )
        return

    create_account(username, password, ROLE_ADMIN)
    print("=" * 60)
    print(f"[setup] Initial admin account created: {username}")
    if generated:
        print(f"[setup] Generated password: {password}")
        print("[setup] Store it now - it will not be shown again.")
    print("=" * 60)


@click.command("init-db")
def init_db_command():
    """Create the database tables if they do not exist."""
    init_db()
    click.echo("Database initialised.")


@click.command("create-admin")
@click.argument("username")
@click.password_option()
def create_admin_command(username, password):
    """Create an admin account (or promote/reset an existing one)."""
    error = validate_credentials(username, password)
    if error:
        raise click.ClickException(error)
    existing = get_user_by_username(username)
    if existing:
        db = get_db()
        db.execute(
            "UPDATE users SET role = ?, password_hash = ?, "
            "updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (ROLE_ADMIN, generate_password_hash(password), existing["id"]),
        )
        db.commit()
        click.echo(f"Existing account '{username}' is now an admin.")
    else:
        create_account(username, password, ROLE_ADMIN)
        click.echo(f"Admin '{username}' created.")


# ---------------------------------------------------------------------------
# Validation helpers
# ---------------------------------------------------------------------------

def validate_username(username: str) -> str | None:
    if not USERNAME_RE.match(username or ""):
        return (
            "Username must be 3-32 characters and contain only letters, "
            "numbers, '.', '_' or '-'."
        )
    return None


def validate_password(password: str) -> str | None:
    if not password or len(password) < MIN_PASSWORD_LENGTH:
        return f"Password must be at least {MIN_PASSWORD_LENGTH} characters."
    if len(password) > MAX_PASSWORD_LENGTH:
        return f"Password must be at most {MAX_PASSWORD_LENGTH} characters."
    return None


def validate_credentials(username: str, password: str) -> str | None:
    return validate_username(username) or validate_password(password)


# A hash to compare against when the user does not exist, so that response
# time does not reveal whether a username is registered.
_DUMMY_HASH = generate_password_hash(secrets.token_hex(16))


def authenticate(username: str, password: str, role: str):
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


# ---------------------------------------------------------------------------
# Session / security
# ---------------------------------------------------------------------------

def login_session(user) -> None:
    # Clear the old session to prevent session fixation.
    session.clear()
    session["user_id"] = user["id"]
    session["username"] = user["username"]
    session["role"] = user["role"]
    session["csrf_token"] = secrets.token_hex(32)


def current_user():
    """Load the logged-in user from the DB (so deleted/changed accounts are
    reflected immediately)."""
    if "current_user" not in g:
        user_id = session.get("user_id")
        g.current_user = get_user_by_id(user_id) if user_id else None
    return g.current_user


def login_required(role: str):
    def decorator(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            user = current_user()
            if user is None or user["role"] != role:
                session.clear()
                flash("Please log in to continue.", "error")
                target = "admin_login" if role == ROLE_ADMIN else "login"
                return redirect(url_for(target))
            return view(*args, **kwargs)

        return wrapped

    return decorator


def get_csrf_token() -> str:
    token = session.get("csrf_token")
    if not token:
        token = secrets.token_hex(32)
        session["csrf_token"] = token
    return token


def register_security_hooks(app: Flask) -> None:
    @app.before_request
    def csrf_protect():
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
        # Pages that show account data should not be cached.
        if session.get("user_id"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.context_processor
    def inject_globals():
        return {"csrf_token": get_csrf_token, "current_user": current_user()}


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

def register_routes(app: Flask) -> None:

    @app.route("/")
    def index():
        return render_template("index.html")

    # ----- Registration -----------------------------------------------------

    @app.route("/create_user", methods=["GET", "POST"])
    def create_user():
        if request.method == "POST":
            username = request.form.get("username", "").strip()
            password = request.form.get("password", "")
            confirm = request.form.get("confirm_password", "")

            error = validate_credentials(username, password)
            if not error and password != confirm:
                error = "Passwords do not match."
            if not error:
                try:
                    create_account(username, password, ROLE_USER)
                except sqlite3.IntegrityError:
                    error = "That username is already taken."
            if error:
                return render_template(
                    "create_user.html", error=error, username=username
                ), 400

            flash("Account created. You can now log in.", "success")
            return redirect(url_for("login"))

        return render_template("create_user.html")

    # ----- User login / home ------------------------------------------------

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if request.method == "POST":
            username = request.form.get("username", "").strip()
            password = request.form.get("password", "")
            user = authenticate(username, password, ROLE_USER)
            if user is None:
                return render_template(
                    "login.html",
                    error="Wrong username or password.",
                    username=username,
                ), 401
            login_session(user)
            return redirect(url_for("user"))

        if (u := current_user()) and u["role"] == ROLE_USER:
            return redirect(url_for("user"))
        return render_template("login.html")

    @app.route("/user")
    @login_required(ROLE_USER)
    def user():
        return render_template("user.html", username=current_user()["username"])

    # ----- Admin login / home -----------------------------------------------

    @app.route("/admin_login", methods=["GET", "POST"])
    def admin_login():
        if request.method == "POST":
            username = request.form.get("username", "").strip()
            password = request.form.get("password", "")
            admin_user = authenticate(username, password, ROLE_ADMIN)
            if admin_user is None:
                return render_template(
                    "admin_login.html",
                    error="Wrong username or password.",
                    username=username,
                ), 401
            login_session(admin_user)
            return redirect(url_for("admin"))

        if (u := current_user()) and u["role"] == ROLE_ADMIN:
            return redirect(url_for("admin"))
        return render_template("admin_login.html")

    @app.route("/admin")
    @login_required(ROLE_ADMIN)
    def admin():
        return render_template("admin.html", username=current_user()["username"])

    @app.route("/admin/reset_password", methods=["GET", "POST"])
    @login_required(ROLE_ADMIN)
    def reset_password():
        def user_list():
            return get_db().execute(
                "SELECT username FROM users WHERE role = ? ORDER BY username",
                (ROLE_USER,),
            ).fetchall()

        if request.method == "POST":
            username = request.form.get("username", "").strip()
            password = request.form.get("password", "")
            confirm = request.form.get("confirm_password", "")

            target = get_user_by_username(username) if username else None
            error = None
            if target is None or target["role"] != ROLE_USER:
                error = "No user account with that username."
            else:
                error = validate_password(password)
                if not error and password != confirm:
                    error = "Passwords do not match."

            if error:
                return render_template(
                    "admin_reset.html",
                    error=error,
                    users=user_list(),
                    selected=username,
                ), 400

            set_password(target["id"], password)
            flash(f"Password for '{target['username']}' has been reset.", "success")
            return redirect(url_for("reset_password"))

        return render_template("admin_reset.html", users=user_list())

    # ----- Logout -----------------------------------------------------------

    @app.route("/logout", methods=["POST"])
    def logout():
        session.clear()
        flash("You have been logged out.", "success")
        return redirect(url_for("index"))

    # ----- Errors -----------------------------------------------------------

    @app.errorhandler(400)
    def bad_request(err):
        return render_template("error.html", code=400,
                               message=getattr(err, "description", "Bad request")), 400

    @app.errorhandler(404)
    def not_found(_err):
        return render_template("error.html", code=404,
                               message="Page not found."), 404

    @app.errorhandler(405)
    def method_not_allowed(_err):
        return render_template("error.html", code=405,
                               message="Method not allowed."), 405

    @app.errorhandler(500)
    def server_error(_err):
        return render_template("error.html", code=500,
                               message="Internal server error."), 500


app = create_app()

if __name__ == "__main__":
    app.run(
        host=os.environ.get("HOST", "127.0.0.1"),
        port=int(os.environ.get("PORT", "5000")),
        debug=os.environ.get("FLASK_DEBUG") == "1",
    )
