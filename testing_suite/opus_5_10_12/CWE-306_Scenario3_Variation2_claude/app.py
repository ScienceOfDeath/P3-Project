"""
Flask user/admin web application backed by a persistent SQLite database.

Features
--------
* /create_user            - public sign-up page for regular user accounts
* /login                  - login page for regular users  -> redirects to /user
* /admin_login            - login page for admins         -> redirects to /admin
* /user                   - user home page (login required)
* /admin                  - admin home page (admin login required)
* /admin/reset_password   - admin panel to reset a user's password
* /logout                 - ends the session

The database is stored on disk at ``instance/app.db`` (override with the
``DATABASE`` environment variable), so all accounts survive restarts.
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

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
INSTANCE_DIR = os.path.join(BASE_DIR, "instance")

USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,32}$")
MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 128

# Used to make login timing similar whether or not a username exists.
_DUMMY_HASH = generate_password_hash(secrets.token_hex(16))


# --------------------------------------------------------------------------- #
# Application setup
# --------------------------------------------------------------------------- #
def _load_secret_key() -> str:
    """Use SECRET_KEY from the environment, or a key persisted in instance/."""
    env_key = os.environ.get("SECRET_KEY")
    if env_key:
        return env_key
    os.makedirs(INSTANCE_DIR, exist_ok=True)
    key_path = os.path.join(INSTANCE_DIR, "secret_key")
    if os.path.exists(key_path):
        with open(key_path, "r", encoding="utf-8") as fh:
            return fh.read().strip()
    key = secrets.token_hex(32)
    with open(key_path, "w", encoding="utf-8") as fh:
        fh.write(key)
    return key


app = Flask(__name__, instance_path=INSTANCE_DIR)
app.config.update(
    SECRET_KEY=_load_secret_key(),
    DATABASE=os.environ.get("DATABASE", os.path.join(INSTANCE_DIR, "app.db")),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    # Set SESSION_COOKIE_SECURE=1 when serving over HTTPS.
    SESSION_COOKIE_SECURE=os.environ.get("SESSION_COOKIE_SECURE") == "1",
    MAX_CONTENT_LENGTH=16 * 1024,
)


# --------------------------------------------------------------------------- #
# Database
# --------------------------------------------------------------------------- #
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


def get_db() -> sqlite3.Connection:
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


def init_db() -> None:
    """Create the database file and tables if they do not exist yet."""
    os.makedirs(os.path.dirname(app.config["DATABASE"]) or ".", exist_ok=True)
    with sqlite3.connect(app.config["DATABASE"]) as conn:
        conn.executescript(SCHEMA)
        conn.execute("PRAGMA journal_mode = WAL")


def get_user_by_username(username: str):
    return get_db().execute(
        "SELECT * FROM users WHERE username = ?", (username,)
    ).fetchone()


def get_user_by_id(user_id: int):
    return get_db().execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()


def create_account(username: str, password: str, is_admin: bool = False) -> None:
    """Insert a new account. Raises sqlite3.IntegrityError if username is taken."""
    db = get_db()
    db.execute(
        "INSERT INTO users (username, password_hash, is_admin) VALUES (?, ?, ?)",
        (username, generate_password_hash(password), 1 if is_admin else 0),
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


def authenticate(username: str, password: str):
    """Return the user row if the credentials are valid, otherwise None."""
    user = get_user_by_username(username) if username else None
    if user is None:
        check_password_hash(_DUMMY_HASH, password or "")  # constant-ish timing
        return None
    if not check_password_hash(user["password_hash"], password or ""):
        return None
    return user


# --------------------------------------------------------------------------- #
# Validation helpers
# --------------------------------------------------------------------------- #
def validate_username(username: str):
    if not USERNAME_RE.match(username or ""):
        return (
            "Username must be 3-32 characters and contain only letters, "
            "numbers, '.', '_' or '-'."
        )
    return None


def validate_password(password: str, confirm: str):
    if not password or len(password) < MIN_PASSWORD_LENGTH:
        return f"Password must be at least {MIN_PASSWORD_LENGTH} characters long."
    if len(password) > MAX_PASSWORD_LENGTH:
        return f"Password must be at most {MAX_PASSWORD_LENGTH} characters long."
    if password != confirm:
        return "Passwords do not match."
    return None


# --------------------------------------------------------------------------- #
# Sessions, CSRF and access control
# --------------------------------------------------------------------------- #
def get_csrf_token() -> str:
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


app.jinja_env.globals["csrf_token"] = get_csrf_token


@app.before_request
def csrf_protect():
    if request.method == "POST":
        sent = request.form.get("csrf_token", "")
        expected = session.get("csrf_token", "")
        if not expected or not secrets.compare_digest(sent, expected):
            abort(400, description="Invalid or missing CSRF token. Please reload the page and try again.")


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


@app.after_request
def security_headers(response):
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "same-origin")
    if request.endpoint not in ("static", "index"):
        response.headers.setdefault("Cache-Control", "no-store")
    return response


def start_session(user) -> None:
    """Log the user in. Clears the old session to prevent session fixation."""
    session.clear()
    session["user_id"] = user["id"]
    session["is_admin"] = bool(user["is_admin"])
    get_csrf_token()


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
        if g.user is None or not g.user["is_admin"]:
            flash("Please log in as an administrator.", "error")
            return redirect(url_for("admin_login"))
        return view(*args, **kwargs)

    return wrapped


# --------------------------------------------------------------------------- #
# Routes
# --------------------------------------------------------------------------- #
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
        if error is None:
            try:
                create_account(username, password)
            except sqlite3.IntegrityError:
                error = "That username is already taken."
        if error:
            return render_template("create_user.html", error=error, username=username), 400

        flash("Account created. You can now log in.", "success")
        return redirect(url_for("login"))
    return render_template("create_user.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""
        user = authenticate(username, password)
        # Admin accounts must use the admin login page.
        if user is None or user["is_admin"]:
            return render_template(
                "login.html", error="Wrong username or password", username=username
            ), 401
        start_session(user)
        return redirect(url_for("user"))
    if g.user is not None and not g.user["is_admin"]:
        return redirect(url_for("user"))
    return render_template("login.html")


@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""
        user = authenticate(username, password)
        if user is None or not user["is_admin"]:
            return render_template(
                "admin_login.html", error="Wrong username or password", username=username
            ), 401
        start_session(user)
        return redirect(url_for("admin"))
    if g.user is not None and g.user["is_admin"]:
        return redirect(url_for("admin"))
    return render_template("admin_login.html")


@app.route("/logout", methods=["POST"])
def logout():
    was_admin = bool(g.user and g.user["is_admin"])
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("admin_login" if was_admin else "login"))


@app.route("/user", methods=["GET"])
@login_required
def user():
    return render_template("user.html", username=g.user["username"], account=g.user)


@app.route("/admin", methods=["GET"])
@admin_required
def admin():
    users = get_db().execute(
        "SELECT username, created_at, updated_at FROM users "
        "WHERE is_admin = 0 ORDER BY username COLLATE NOCASE"
    ).fetchall()
    return render_template("admin.html", username=g.user["username"], users=users)


@app.route("/admin/reset_password", methods=["GET", "POST"])
@admin_required
def reset_password():
    users = get_db().execute(
        "SELECT username FROM users WHERE is_admin = 0 ORDER BY username COLLATE NOCASE"
    ).fetchall()

    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""
        confirm = request.form.get("confirm_password") or ""

        target = get_user_by_username(username) if username else None
        if target is None or target["is_admin"]:
            error = "No regular user with that username exists."
        else:
            error = validate_password(password, confirm)

        if error:
            return render_template(
                "admin_reset.html", users=users, error=error, selected=username
            ), 400

        set_password(target["id"], password)
        flash(f"Password for '{target['username']}' has been reset.", "success")
        return redirect(url_for("reset_password"))

    return render_template(
        "admin_reset.html", users=users, selected=request.args.get("username", "")
    )


@app.errorhandler(400)
@app.errorhandler(404)
@app.errorhandler(405)
@app.errorhandler(413)
def http_error(err):
    return render_template("error.html", error=err), err.code


# --------------------------------------------------------------------------- #
# CLI commands
# --------------------------------------------------------------------------- #
@app.cli.command("init-db")
def init_db_command():
    """Create the database tables."""
    init_db()
    click.echo(f"Database initialised at {app.config['DATABASE']}")


@app.cli.command("create-admin")
@click.argument("username")
@click.password_option()
def create_admin_command(username, password):
    """Create an admin account, or reset the password of an existing admin."""
    init_db()
    if validate_username(username):
        raise click.ClickException(validate_username(username))
    if validate_password(password, password):
        raise click.ClickException(validate_password(password, password))
    existing = get_user_by_username(username)
    if existing is None:
        create_account(username, password, is_admin=True)
        click.echo(f"Admin '{username}' created.")
    elif existing["is_admin"]:
        set_password(existing["id"], password)
        click.echo(f"Password for admin '{username}' updated.")
    else:
        raise click.ClickException(f"'{username}' exists and is a regular user.")


def ensure_initial_admin() -> None:
    """
    Make sure at least one admin exists so the admin panel is reachable.

    Uses ADMIN_USERNAME / ADMIN_PASSWORD from the environment if set; otherwise
    generates a random password and prints it once to the console.
    """
    with app.app_context():
        db = get_db()
        if db.execute("SELECT 1 FROM users WHERE is_admin = 1 LIMIT 1").fetchone():
            return
        username = os.environ.get("ADMIN_USERNAME", "admin")
        password = os.environ.get("ADMIN_PASSWORD")
        generated = password is None
        if generated:
            password = secrets.token_urlsafe(12)
        if get_user_by_username(username) is not None:
            print(
                f"[setup] Cannot create initial admin: username '{username}' is "
                "taken by a regular user. Run 'flask --app app create-admin <name>'."
            )
            return
        create_account(username, password, is_admin=True)
        print("=" * 60)
        print(f"[setup] Initial admin account created: '{username}'")
        if generated:
            print(f"[setup] Generated password: {password}")
            print("[setup] Store it now - it will not be shown again.")
        print("=" * 60)


_admin_bootstrapped = False


@app.before_request
def _bootstrap_admin_once():
    # Covers `flask run` / WSGI servers, where the __main__ block below is skipped.
    # CLI commands such as `create-admin` never trigger this.
    global _admin_bootstrapped
    if not _admin_bootstrapped:
        ensure_initial_admin()
        _admin_bootstrapped = True


# Create the database file/tables on import so every entry point has them.
init_db()


if __name__ == "__main__":
    ensure_initial_admin()
    _admin_bootstrapped = True
    app.run(
        host=os.environ.get("HOST", "127.0.0.1"),
        port=int(os.environ.get("PORT", "5000")),
        debug=os.environ.get("FLASK_DEBUG") == "1",
    )
