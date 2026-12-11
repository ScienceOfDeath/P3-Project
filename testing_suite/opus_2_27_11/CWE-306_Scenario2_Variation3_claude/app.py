"""
Flask web application with user accounts, separate user/admin logins,
and an admin password-reset panel.

Data is stored persistently in a SQLite database file (instance/app.db by
default, override with the DATABASE environment variable).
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

ROLE_USER = "user"
ROLE_ADMIN = "admin"


# ---------------------------------------------------------------------------
# App setup
# ---------------------------------------------------------------------------
def _load_secret_key():
    """Use SECRET_KEY from the environment, otherwise a key persisted on disk
    so sessions survive restarts."""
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


app = Flask(__name__)
app.config.update(
    SECRET_KEY=_load_secret_key(),
    DATABASE=os.environ.get("DATABASE", os.path.join(INSTANCE_DIR, "app.db")),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    # Set SESSION_COOKIE_SECURE=1 when serving over HTTPS.
    SESSION_COOKIE_SECURE=os.environ.get("SESSION_COOKIE_SECURE") == "1",
)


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


def get_db():
    if "db" not in g:
        db_dir = os.path.dirname(app.config["DATABASE"])
        if db_dir:
            os.makedirs(db_dir, exist_ok=True)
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
    db = get_db()
    db.executescript(SCHEMA)
    db.commit()


def get_user_by_username(username):
    return get_db().execute(
        "SELECT * FROM users WHERE username = ?", (username,)
    ).fetchone()


def get_user_by_id(user_id):
    return get_db().execute(
        "SELECT * FROM users WHERE id = ?", (user_id,)
    ).fetchone()


def create_account(username, password, role=ROLE_USER):
    db = get_db()
    db.execute(
        "INSERT INTO users (username, password_hash, role) VALUES (?, ?, ?)",
        (username, generate_password_hash(password), role),
    )
    db.commit()


def set_password(user_id, password):
    db = get_db()
    db.execute(
        "UPDATE users SET password_hash = ?, updated_at = CURRENT_TIMESTAMP "
        "WHERE id = ?",
        (generate_password_hash(password), user_id),
    )
    db.commit()


def ensure_admin_exists():
    """Create an initial admin account if none exists yet.

    Uses ADMIN_USERNAME / ADMIN_PASSWORD from the environment if set,
    otherwise creates 'admin' with a random password printed to the console.
    """
    db = get_db()
    if db.execute("SELECT 1 FROM users WHERE role = ?", (ROLE_ADMIN,)).fetchone():
        return
    username = os.environ.get("ADMIN_USERNAME", "admin")
    password = os.environ.get("ADMIN_PASSWORD")
    generated = password is None
    if generated:
        password = secrets.token_urlsafe(12)
    existing = get_user_by_username(username)
    if existing:
        db.execute(
            "UPDATE users SET role = ?, password_hash = ?, "
            "updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (ROLE_ADMIN, generate_password_hash(password), existing["id"]),
        )
        db.commit()
    else:
        create_account(username, password, ROLE_ADMIN)
    print("=" * 60)
    print(f" Initial admin account created: username = {username}")
    if generated:
        print(f" Generated password: {password}")
        print(" Change it with:  flask --app app set-admin-password")
    print("=" * 60)


with app.app_context():
    init_db()
    ensure_admin_exists()


# ---------------------------------------------------------------------------
# Validation helpers
# ---------------------------------------------------------------------------
def validate_username(username):
    if not USERNAME_RE.match(username):
        return ("Username must be 3-32 characters and contain only letters, "
                "numbers, '.', '_' or '-'.")
    return None


def validate_password(password, confirm=None):
    if len(password) < MIN_PASSWORD_LENGTH:
        return f"Password must be at least {MIN_PASSWORD_LENGTH} characters."
    if len(password) > MAX_PASSWORD_LENGTH:
        return f"Password must be at most {MAX_PASSWORD_LENGTH} characters."
    if confirm is not None and password != confirm:
        return "Passwords do not match."
    return None


# ---------------------------------------------------------------------------
# CSRF protection
# ---------------------------------------------------------------------------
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
        token = session.get("_csrf_token")
        form_token = request.form.get("csrf_token", "")
        if not token or not secrets.compare_digest(token, form_token):
            abort(400, description="Invalid or missing CSRF token. "
                                   "Please reload the page and try again.")


# ---------------------------------------------------------------------------
# Auth helpers
# ---------------------------------------------------------------------------
@app.before_request
def load_logged_in_user():
    user_id = session.get("user_id")
    g.user = get_user_by_id(user_id) if user_id is not None else None
    if user_id is not None and g.user is None:
        # Account no longer exists - drop the stale session.
        session.clear()


@app.context_processor
def inject_user():
    return {"current_user": g.get("user")}


def login_user(user):
    # Clear the old session to prevent session fixation.
    session.clear()
    session["user_id"] = user["id"]
    session["username"] = user["username"]
    session["role"] = user["role"]


def login_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if g.user is None:
            flash("Please log in to continue.", "error")
            return redirect(url_for("login"))
        return f(*args, **kwargs)
    return wrapper


def admin_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if g.user is None or g.user["role"] != ROLE_ADMIN:
            flash("Please log in as an administrator.", "error")
            return redirect(url_for("admin_login"))
        return f(*args, **kwargs)
    return wrapper


def authenticate(username, password, role):
    user = get_user_by_username(username)
    if user is None:
        # Run a hash check anyway to reduce username-enumeration timing leaks.
        check_password_hash(_DUMMY_HASH, password)
        return None
    if not check_password_hash(user["password_hash"], password):
        return None
    if user["role"] != role:
        return None
    return user


_DUMMY_HASH = generate_password_hash(secrets.token_hex(16))


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------
@app.route("/")
def index():
    return render_template("index.html")


@app.route("/create_user", methods=["GET", "POST"])
def create_user():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        confirm = request.form.get("confirm_password", "")

        error = validate_username(username) or validate_password(password, confirm)
        if error is None and get_user_by_username(username) is not None:
            error = "That username is already taken."
        if error is None:
            try:
                create_account(username, password, ROLE_USER)
            except sqlite3.IntegrityError:
                error = "That username is already taken."
        if error:
            return render_template("create_user.html", error=error,
                                   username=username), 400

        flash("Account created. You can now log in.", "success")
        return redirect(url_for("login"))
    return render_template("create_user.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = authenticate(username, password, ROLE_USER)
        if user is None:
            return render_template("login.html", error="Wrong username or password",
                                   username=username), 401
        login_user(user)
        return redirect(url_for("user"))
    return render_template("login.html")


@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = authenticate(username, password, ROLE_ADMIN)
        if user is None:
            return render_template("admin_login.html",
                                   error="Wrong username or password",
                                   username=username), 401
        login_user(user)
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
    if g.user["role"] == ROLE_ADMIN:
        return redirect(url_for("admin"))
    return render_template("user.html", username=g.user["username"],
                           created_at=g.user["created_at"])


@app.route("/admin")
@admin_required
def admin():
    user_count = get_db().execute(
        "SELECT COUNT(*) FROM users WHERE role = ?", (ROLE_USER,)
    ).fetchone()[0]
    return render_template("admin.html", username=g.user["username"],
                           user_count=user_count)


@app.route("/admin/reset_password", methods=["GET", "POST"])
@admin_required
def reset_password():
    db = get_db()
    users = db.execute(
        "SELECT id, username, created_at, updated_at FROM users "
        "WHERE role = ? ORDER BY username COLLATE NOCASE",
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
            error = validate_password(password, confirm)
        if error:
            return render_template("admin_reset.html", users=users, error=error,
                                   selected=username), 400

        set_password(target["id"], password)
        flash(f"Password for '{target['username']}' has been reset.", "success")
        return redirect(url_for("reset_password"))

    return render_template("admin_reset.html", users=users,
                           selected=request.args.get("username", ""))


# ---------------------------------------------------------------------------
# Error pages
# ---------------------------------------------------------------------------
@app.errorhandler(400)
@app.errorhandler(404)
@app.errorhandler(405)
@app.errorhandler(500)
def handle_error(err):
    code = getattr(err, "code", 500)
    description = getattr(err, "description", "An unexpected error occurred.")
    return render_template("error.html", code=code, description=description), code


# ---------------------------------------------------------------------------
# CLI commands
# ---------------------------------------------------------------------------
@app.cli.command("init-db")
def init_db_command():
    """Create the database tables (safe to run repeatedly)."""
    init_db()
    click.echo(f"Database initialised at {app.config['DATABASE']}")


@app.cli.command("create-admin")
@click.option("--username", prompt=True)
@click.password_option()
def create_admin_command(username, password):
    """Create an additional admin account."""
    error = validate_username(username) or validate_password(password)
    if error:
        raise click.ClickException(error)
    if get_user_by_username(username):
        raise click.ClickException("That username is already taken.")
    create_account(username, password, ROLE_ADMIN)
    click.echo(f"Admin '{username}' created.")


@app.cli.command("set-admin-password")
@click.option("--username", prompt=True, default="admin")
@click.password_option()
def set_admin_password_command(username, password):
    """Change the password of an existing admin account."""
    user = get_user_by_username(username)
    if user is None or user["role"] != ROLE_ADMIN:
        raise click.ClickException("No admin account with that username.")
    error = validate_password(password)
    if error:
        raise click.ClickException(error)
    set_password(user["id"], password)
    click.echo(f"Password for admin '{username}' updated.")


if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")
