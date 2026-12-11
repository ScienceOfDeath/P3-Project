import os
import re
import secrets
import sqlite3
from functools import wraps

import click
from flask import (
    Flask, abort, flash, g, redirect, render_template, request, session, url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
INSTANCE_DIR = os.path.join(BASE_DIR, "instance")
os.makedirs(INSTANCE_DIR, exist_ok=True)

USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,32}$")
MIN_PASSWORD_LENGTH = 8


def _load_secret_key():
    """Use SECRET_KEY from the environment, otherwise a key persisted on disk
    so sessions survive restarts."""
    env_key = os.environ.get("SECRET_KEY")
    if env_key:
        return env_key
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
    DATABASE=os.environ.get("DATABASE_PATH", os.path.join(INSTANCE_DIR, "app.db")),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("SESSION_COOKIE_SECURE", "0") == "1",
)


# --------------------------------------------------------------------------
# Database
# --------------------------------------------------------------------------

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    username      TEXT    NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT    NOT NULL,
    is_admin      INTEGER NOT NULL DEFAULT 0,
    created_at    TEXT    NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""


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
    """Create tables and make sure at least one admin account exists."""
    db = get_db()
    db.executescript(SCHEMA)
    db.commit()

    has_admin = db.execute("SELECT 1 FROM users WHERE is_admin = 1 LIMIT 1").fetchone()
    if not has_admin:
        username = os.environ.get("ADMIN_USERNAME", "admin")
        password = os.environ.get("ADMIN_PASSWORD")
        generated = password is None
        if generated:
            password = secrets.token_urlsafe(12)
        create_user_record(username, password, is_admin=True)
        print("=" * 60)
        print(f" Initial admin account created: username='{username}'")
        if generated:
            print(f" Generated password: {password}")
            print(" Change it with: flask --app app set-password", username)
        print("=" * 60)


def get_user_by_username(username):
    return get_db().execute(
        "SELECT * FROM users WHERE username = ?", (username,)
    ).fetchone()


def get_user_by_id(user_id):
    return get_db().execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()


def create_user_record(username, password, is_admin=False):
    db = get_db()
    db.execute(
        "INSERT INTO users (username, password_hash, is_admin) VALUES (?, ?, ?)",
        (username, generate_password_hash(password), 1 if is_admin else 0),
    )
    db.commit()


def update_password(user_id, password):
    db = get_db()
    db.execute(
        "UPDATE users SET password_hash = ? WHERE id = ?",
        (generate_password_hash(password), user_id),
    )
    db.commit()


def validate_credentials_input(username, password, confirm=None):
    """Return an error message, or None if input is valid."""
    if not USERNAME_RE.match(username or ""):
        return "Username must be 3-32 characters: letters, digits, '_', '.' or '-'."
    return validate_password(password, confirm)


def validate_password(password, confirm=None):
    if not password or len(password) < MIN_PASSWORD_LENGTH:
        return f"Password must be at least {MIN_PASSWORD_LENGTH} characters."
    if confirm is not None and password != confirm:
        return "Passwords do not match."
    return None


with app.app_context():
    init_db()


# --------------------------------------------------------------------------
# CLI helpers
# --------------------------------------------------------------------------

@app.cli.command("create-admin")
@click.argument("username")
@click.password_option()
def create_admin_command(username, password):
    """Create an additional admin account."""
    error = validate_credentials_input(username, password)
    if error:
        raise click.ClickException(error)
    if get_user_by_username(username):
        raise click.ClickException("That username already exists.")
    create_user_record(username, password, is_admin=True)
    click.echo(f"Admin '{username}' created.")


@app.cli.command("set-password")
@click.argument("username")
@click.password_option()
def set_password_command(username, password):
    """Set the password of any account (including admins)."""
    error = validate_password(password)
    if error:
        raise click.ClickException(error)
    user = get_user_by_username(username)
    if not user:
        raise click.ClickException("No such user.")
    update_password(user["id"], password)
    click.echo(f"Password for '{username}' updated.")


# --------------------------------------------------------------------------
# Security helpers: CSRF + auth decorators
# --------------------------------------------------------------------------

def get_csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_hex(32)
    return session["csrf_token"]


app.jinja_env.globals["csrf_token"] = get_csrf_token


@app.before_request
def csrf_protect():
    if request.method == "POST":
        token = session.get("csrf_token")
        submitted = request.form.get("csrf_token", "")
        if not token or not secrets.compare_digest(token, submitted):
            abort(400, description="Invalid or missing CSRF token. Reload the page and try again.")


@app.before_request
def load_current_user():
    g.user = None
    user_id = session.get("user_id")
    if user_id is not None:
        g.user = get_user_by_id(user_id)
        if g.user is None:  # account was deleted
            session.clear()


def login_user(user):
    session.clear()  # prevent session fixation
    session["user_id"] = user["id"]
    session["username"] = user["username"]
    session["is_admin"] = bool(user["is_admin"])


def login_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if g.user is None:
            return redirect(url_for("login", next=request.path))
        return f(*args, **kwargs)
    return wrapper


def admin_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if g.user is None:
            return redirect(url_for("admin_login"))
        if not g.user["is_admin"]:
            abort(403)
        return f(*args, **kwargs)
    return wrapper


# --------------------------------------------------------------------------
# Routes
# --------------------------------------------------------------------------

@app.route("/")
def index():
    return render_template("index.html")


@app.route("/create_user", methods=["GET", "POST"])
def create_user():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        confirm = request.form.get("confirm_password", "")

        error = validate_credentials_input(username, password, confirm)
        if not error and get_user_by_username(username):
            error = "That username is already taken."
        if error:
            return render_template("create_user.html", error=error, username=username), 400

        try:
            create_user_record(username, password)
        except sqlite3.IntegrityError:
            return render_template(
                "create_user.html", error="That username is already taken.", username=username
            ), 400
        flash("Account created. You can now log in.", "success")
        return redirect(url_for("login"))
    return render_template("create_user.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = get_user_by_username(username)
        if user and not user["is_admin"] and check_password_hash(user["password_hash"], password):
            login_user(user)
            return redirect(url_for("user"))
        return render_template("login.html", error="Wrong username or password", username=username), 401
    if g.user is not None and not g.user["is_admin"]:
        return redirect(url_for("user"))
    return render_template("login.html")


@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = get_user_by_username(username)
        if user and user["is_admin"] and check_password_hash(user["password_hash"], password):
            login_user(user)
            return redirect(url_for("admin"))
        return render_template("admin_login.html", error="Wrong username or password", username=username), 401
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
    if g.user["is_admin"]:
        return redirect(url_for("admin"))
    return render_template("user.html", username=g.user["username"], created_at=g.user["created_at"])


@app.route("/admin")
@admin_required
def admin():
    user_count = get_db().execute("SELECT COUNT(*) FROM users WHERE is_admin = 0").fetchone()[0]
    return render_template("admin.html", username=g.user["username"], user_count=user_count)


@app.route("/admin/reset_password", methods=["GET", "POST"])
@admin_required
def reset_password():
    users = get_db().execute(
        "SELECT id, username, created_at FROM users WHERE is_admin = 0 ORDER BY username COLLATE NOCASE"
    ).fetchall()

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        confirm = request.form.get("confirm_password", "")

        target = get_user_by_username(username)
        error = None
        if target is None or target["is_admin"]:
            error = "No such user."
        else:
            error = validate_password(password, confirm)
        if error:
            return render_template("admin_reset.html", users=users, error=error, selected=username), 400

        update_password(target["id"], password)
        flash(f"Password for '{target['username']}' has been reset.", "success")
        return redirect(url_for("reset_password"))

    return render_template("admin_reset.html", users=users)


@app.errorhandler(400)
@app.errorhandler(403)
@app.errorhandler(404)
def handle_error(err):
    return render_template("error.html", code=err.code, name=err.name, description=err.description), err.code


if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG", "0") == "1")
