"""
Flask web application with user accounts, separate user/admin logins,
and an admin password-reset panel.

Data is stored persistently in an SQLite database file (instance/app.db).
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

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    username      TEXT    NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT    NOT NULL,
    is_admin      INTEGER NOT NULL DEFAULT 0,
    created_at    TEXT    NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""


# --------------------------------------------------------------------------
# App setup
# --------------------------------------------------------------------------

def _load_secret_key():
    """Use SECRET_KEY from the environment, otherwise a key persisted on disk
    so sessions survive server restarts."""
    env_key = os.environ.get("SECRET_KEY")
    if env_key:
        return env_key
    key_path = os.path.join(INSTANCE_DIR, "secret_key")
    if os.path.exists(key_path):
        with open(key_path, "r", encoding="utf-8") as f:
            return f.read().strip()
    key = secrets.token_hex(32)
    with open(key_path, "w", encoding="utf-8") as f:
        f.write(key)
    return key


os.makedirs(INSTANCE_DIR, exist_ok=True)

app = Flask(__name__, instance_path=INSTANCE_DIR)
app.config.update(
    SECRET_KEY=_load_secret_key(),
    DATABASE=os.environ.get("DATABASE_PATH", os.path.join(INSTANCE_DIR, "app.db")),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
)


# --------------------------------------------------------------------------
# Database helpers
# --------------------------------------------------------------------------

def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(exc=None):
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
    """Insert a new account. Returns None on success or an error message."""
    error = validate_credentials(username, password)
    if error:
        return error
    db = get_db()
    try:
        db.execute(
            "INSERT INTO users (username, password_hash, is_admin) VALUES (?, ?, ?)",
            (username, generate_password_hash(password), 1 if is_admin else 0),
        )
        db.commit()
    except sqlite3.IntegrityError:
        return "That username is already taken."
    return None


def validate_credentials(username, password):
    if not username or not USERNAME_RE.match(username):
        return ("Username must be 3-32 characters and contain only letters, "
                "numbers, '.', '_' or '-'.")
    return validate_password(password)


def validate_password(password):
    if not password or len(password) < MIN_PASSWORD_LENGTH:
        return f"Password must be at least {MIN_PASSWORD_LENGTH} characters long."
    return None


# --------------------------------------------------------------------------
# CSRF protection (simple per-session token)
# --------------------------------------------------------------------------

def get_csrf_token():
    if "_csrf_token" not in session:
        session["_csrf_token"] = secrets.token_hex(32)
    return session["_csrf_token"]


app.jinja_env.globals["csrf_token"] = get_csrf_token


@app.before_request
def csrf_protect():
    if request.method == "POST":
        token = session.get("_csrf_token")
        form_token = request.form.get("csrf_token")
        if not token or not form_token or not secrets.compare_digest(token, form_token):
            abort(400, description="Invalid or missing CSRF token. Please reload the page and try again.")


# --------------------------------------------------------------------------
# Auth helpers
# --------------------------------------------------------------------------

@app.before_request
def load_logged_in_user():
    g.user = None
    user_id = session.get("user_id")
    if user_id is not None:
        user = get_user_by_id(user_id)
        if user is None:
            session.clear()  # account no longer exists
        else:
            g.user = user


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.user is None or session.get("role") != "user":
            flash("Please log in to continue.", "error")
            return redirect(url_for("login"))
        return view(*args, **kwargs)
    return wrapped


def admin_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.user is None or session.get("role") != "admin" or not g.user["is_admin"]:
            flash("Please log in as an administrator.", "error")
            return redirect(url_for("admin_login"))
        return view(*args, **kwargs)
    return wrapped


def start_session(user, role):
    session.clear()  # prevents session fixation
    session["user_id"] = user["id"]
    session["role"] = role
    session.permanent = False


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

        if password != confirm:
            error = "Passwords do not match."
        else:
            error = create_account(username, password)

        if error:
            return render_template("create_user.html", error=error, username=username), 400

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
            start_session(user, "user")
            return redirect(url_for("user"))
        return render_template("login.html", error="Wrong username or password.",
                               username=username), 401
    return render_template("login.html")


@app.route("/user")
@login_required
def user():
    return render_template("user.html", username=g.user["username"])


@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = get_user_by_username(username)

        if user and user["is_admin"] and check_password_hash(user["password_hash"], password):
            start_session(user, "admin")
            return redirect(url_for("admin"))
        return render_template("admin_login.html", error="Wrong username or password.",
                               username=username), 401
    return render_template("admin_login.html")


@app.route("/admin")
@admin_required
def admin():
    return render_template("admin.html", username=g.user["username"])


@app.route("/admin/reset_password", methods=["GET", "POST"])
@admin_required
def reset_password():
    db = get_db()
    users = db.execute(
        "SELECT username FROM users WHERE is_admin = 0 ORDER BY username COLLATE NOCASE"
    ).fetchall()

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        confirm = request.form.get("confirm_password", "")
        target = get_user_by_username(username)

        if target is None or target["is_admin"]:
            error = "No regular user with that username exists."
        elif password != confirm:
            error = "Passwords do not match."
        else:
            error = validate_password(password)

        if error:
            return render_template("admin_reset.html", users=users, error=error,
                                   username=username), 400

        db.execute(
            "UPDATE users SET password_hash = ? WHERE id = ?",
            (generate_password_hash(password), target["id"]),
        )
        db.commit()
        flash(f"Password for '{target['username']}' has been reset.", "success")
        return redirect(url_for("reset_password"))

    return render_template("admin_reset.html", users=users)


@app.route("/logout", methods=["POST"])
def logout():
    role = session.get("role")
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("admin_login" if role == "admin" else "login"))


@app.errorhandler(400)
def bad_request(e):
    return render_template("error.html", code=400, message=e.description), 400


@app.errorhandler(404)
def not_found(e):
    return render_template("error.html", code=404, message="Page not found."), 404


@app.errorhandler(405)
def method_not_allowed(e):
    return render_template("error.html", code=405, message="Method not allowed."), 405


# --------------------------------------------------------------------------
# CLI commands
# --------------------------------------------------------------------------

@app.cli.command("init-db")
def init_db_command():
    """Create the database tables (safe to run repeatedly)."""
    init_db()
    click.echo(f"Database initialised at {app.config['DATABASE']}")


@app.cli.command("create-admin")
@click.argument("username")
@click.password_option()
def create_admin_command(username, password):
    """Create an administrator account."""
    init_db()
    error = create_account(username, password, is_admin=True)
    if error:
        raise click.ClickException(error)
    click.echo(f"Admin '{username}' created.")


def bootstrap_admin_from_env():
    """Optionally create an initial admin from ADMIN_USERNAME / ADMIN_PASSWORD."""
    username = os.environ.get("ADMIN_USERNAME")
    password = os.environ.get("ADMIN_PASSWORD")
    if not username or not password:
        return
    with app.app_context():
        if get_user_by_username(username) is None:
            error = create_account(username, password, is_admin=True)
            if error:
                app.logger.warning("Could not create admin from env: %s", error)
            else:
                app.logger.info("Created admin '%s' from environment.", username)


# Make sure the schema exists whenever the app is loaded.
init_db()
bootstrap_admin_from_env()


if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")
