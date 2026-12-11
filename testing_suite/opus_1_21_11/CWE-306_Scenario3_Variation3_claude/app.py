"""
Flask user/admin web application with a persistent SQLite database.

Run:
    pip install -r requirements.txt
    python app.py                # or: flask --app app run

On first start, if no admin account exists, one is created automatically.
Set ADMIN_USERNAME / ADMIN_PASSWORD environment variables to choose the
credentials; otherwise a random password is generated and printed once to
the console. You can (re)set an admin at any time with:

    flask --app app create-admin
"""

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

app = Flask(__name__, instance_path=os.path.join(BASE_DIR, "instance"))
os.makedirs(app.instance_path, exist_ok=True)

USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,32}$")
MIN_PASSWORD_LEN = 8
MAX_PASSWORD_LEN = 128


# --------------------------------------------------------------------------
# Configuration
# --------------------------------------------------------------------------

def _load_secret_key():
    """Use SECRET_KEY env var, or a key persisted in the instance folder so
    sessions survive restarts."""
    env_key = os.environ.get("SECRET_KEY")
    if env_key:
        return env_key
    key_file = os.path.join(app.instance_path, "secret_key")
    if os.path.exists(key_file):
        with open(key_file, "r", encoding="utf-8") as f:
            key = f.read().strip()
            if key:
                return key
    key = secrets.token_hex(32)
    with open(key_file, "w", encoding="utf-8") as f:
        f.write(key)
    return key


app.config.update(
    SECRET_KEY=_load_secret_key(),
    DATABASE=os.environ.get("DATABASE_PATH", os.path.join(app.instance_path, "app.db")),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    # Set SESSION_COOKIE_SECURE=1 when serving over HTTPS.
    SESSION_COOKIE_SECURE=os.environ.get("SESSION_COOKIE_SECURE") == "1",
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
    is_admin        INTEGER NOT NULL DEFAULT 0,
    session_version INTEGER NOT NULL DEFAULT 0,
    created_at      TEXT    NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at      TEXT    NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


@app.teardown_appcontext
def close_db(exc=None):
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


def create_user_record(username, password, is_admin=False):
    db = get_db()
    db.execute(
        "INSERT INTO users (username, password_hash, is_admin) VALUES (?, ?, ?)",
        (username, generate_password_hash(password), 1 if is_admin else 0),
    )
    db.commit()


def set_password(user_id, password):
    """Update a password and bump session_version so existing sessions for
    that user are invalidated."""
    db = get_db()
    db.execute(
        "UPDATE users SET password_hash = ?, session_version = session_version + 1, "
        "updated_at = CURRENT_TIMESTAMP WHERE id = ?",
        (generate_password_hash(password), user_id),
    )
    db.commit()


def ensure_admin_exists():
    db = get_db()
    if db.execute("SELECT 1 FROM users WHERE is_admin = 1 LIMIT 1").fetchone():
        return
    username = os.environ.get("ADMIN_USERNAME", "admin")
    password = os.environ.get("ADMIN_PASSWORD")
    generated = password is None
    if generated:
        password = secrets.token_urlsafe(12)
    if get_user_by_username(username):
        # A regular user already owns that name; promote nobody silently.
        print(f"[setup] Cannot create admin '{username}': username taken. "
              f"Use 'flask --app app create-admin' with another name.")
        return
    create_user_record(username, password, is_admin=True)
    print("=" * 60)
    print(f"[setup] Admin account created: username='{username}'")
    if generated:
        print(f"[setup] Generated password: {password}")
        print("[setup] This is shown only once. Store it safely.")
    print("=" * 60)


with app.app_context():
    init_db()
    ensure_admin_exists()


@app.cli.command("init-db")
def init_db_command():
    """Create database tables if they don't exist."""
    init_db()
    click.echo(f"Database initialised at {app.config['DATABASE']}")


@app.cli.command("create-admin")
@click.option("--username", prompt=True)
@click.password_option()
def create_admin_command(username, password):
    """Create an admin, or reset the password of an existing admin."""
    err = validate_credentials(username, password)
    if err:
        raise click.ClickException(err)
    existing = get_user_by_username(username)
    if existing:
        if not existing["is_admin"]:
            raise click.ClickException("That username belongs to a regular user.")
        set_password(existing["id"], password)
        click.echo(f"Password updated for admin '{username}'.")
    else:
        create_user_record(username, password, is_admin=True)
        click.echo(f"Admin '{username}' created.")


# --------------------------------------------------------------------------
# Validation, CSRF, auth helpers
# --------------------------------------------------------------------------

def validate_credentials(username, password):
    if not username or not USERNAME_RE.match(username):
        return ("Username must be 3-32 characters and contain only letters, "
                "numbers, '.', '_' or '-'.")
    return validate_password(password)


def validate_password(password):
    if not password or len(password) < MIN_PASSWORD_LEN:
        return f"Password must be at least {MIN_PASSWORD_LEN} characters."
    if len(password) > MAX_PASSWORD_LEN:
        return f"Password must be at most {MAX_PASSWORD_LEN} characters."
    return None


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
            abort(400, description="Invalid or missing CSRF token. Reload the page and try again.")


@app.before_request
def load_current_user():
    g.user = None
    user_id = session.get("user_id")
    if user_id is None:
        return
    user = get_user_by_id(user_id)
    # Drop the session if the account vanished or its password was reset.
    if user is None or user["session_version"] != session.get("session_version"):
        session.clear()
        return
    g.user = user


@app.context_processor
def inject_user():
    return {"current_user": g.get("user")}


def login_session(user):
    session.clear()  # prevent session fixation
    session["user_id"] = user["id"]
    session["session_version"] = user["session_version"]
    session["role"] = "admin" if user["is_admin"] else "user"
    session.permanent = False


def user_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.user is None or g.user["is_admin"]:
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


# A precomputed hash so failed logins for unknown users take similar time.
_DUMMY_HASH = generate_password_hash(secrets.token_hex(16))


def authenticate(username, password, admin):
    user = get_user_by_username(username or "")
    if user is None:
        check_password_hash(_DUMMY_HASH, password or "")
        return None
    if not check_password_hash(user["password_hash"], password or ""):
        return None
    if bool(user["is_admin"]) != admin:
        return None
    return user


# --------------------------------------------------------------------------
# Routes
# --------------------------------------------------------------------------

@app.route("/")
def index():
    return render_template("index.html")


@app.route("/create_user", methods=["POST", "GET"])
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
        if error:
            return render_template("create_user.html", error=error, username=username), 400

        try:
            create_user_record(username, password)
        except sqlite3.IntegrityError:
            return render_template("create_user.html", error="That username is already taken.",
                                   username=username), 400
        flash("Account created. You can now log in.", "success")
        return redirect(url_for("login"))
    return render_template("create_user.html")


@app.route("/login", methods=["POST", "GET"])
def login():
    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""
        user = authenticate(username, password, admin=False)
        if user:
            login_session(user)
            return redirect(url_for("user"))
        return render_template("login.html", error="Wrong username or password",
                               username=username), 401
    if g.user is not None and not g.user["is_admin"]:
        return redirect(url_for("user"))
    return render_template("login.html")


@app.route("/admin_login", methods=["POST", "GET"])
def admin_login():
    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""
        user = authenticate(username, password, admin=True)
        if user:
            login_session(user)
            return redirect(url_for("admin"))
        return render_template("admin_login.html", error="Wrong username or password",
                               username=username), 401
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
@user_required
def user():
    return render_template("user.html", username=g.user["username"],
                           created_at=g.user["created_at"])


@app.route("/admin", methods=["GET"])
@admin_required
def admin():
    count = get_db().execute("SELECT COUNT(*) FROM users WHERE is_admin = 0").fetchone()[0]
    return render_template("admin.html", username=g.user["username"], user_count=count)


@app.route("/admin/reset_password", methods=["POST", "GET"])
@admin_required
def reset_password():
    users = get_db().execute(
        "SELECT username FROM users WHERE is_admin = 0 ORDER BY username COLLATE NOCASE"
    ).fetchall()

    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""
        target = get_user_by_username(username)

        error = None
        if target is None or target["is_admin"]:
            error = "No such user."
        else:
            error = validate_password(password)
        if error:
            return render_template("admin_reset.html", users=users, error=error,
                                   selected=username), 400

        set_password(target["id"], password)
        flash(f"Password for '{target['username']}' has been reset.", "success")
        return redirect(url_for("reset_password"))

    return render_template("admin_reset.html", users=users)


@app.errorhandler(400)
def bad_request(e):
    return render_template("error.html", code=400, message=e.description), 400


@app.errorhandler(404)
def not_found(e):
    return render_template("error.html", code=404, message="Page not found."), 404


@app.errorhandler(413)
def too_large(e):
    return render_template("error.html", code=413, message="Request too large."), 413


if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")
