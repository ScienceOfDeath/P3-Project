"""User/admin account web application.

Run:
    pip install -r requirements.txt
    flask --app app create-admin          # create the first admin account
    flask --app app run                   # or: python app.py
"""

import os
import re
import secrets
import sqlite3
from datetime import datetime, timedelta, timezone
from functools import wraps
from getpass import getpass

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

app = Flask(__name__, instance_relative_config=True)
os.makedirs(app.instance_path, exist_ok=True)


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

def _load_secret_key():
    """Use SECRET_KEY from the environment, otherwise a key persisted in the
    instance folder so sessions survive restarts."""
    env_key = os.environ.get("SECRET_KEY")
    if env_key:
        return env_key
    key_path = os.path.join(app.instance_path, "secret_key")
    if os.path.exists(key_path):
        with open(key_path, "r", encoding="utf-8") as fh:
            key = fh.read().strip()
            if key:
                return key
    key = secrets.token_hex(32)
    with open(key_path, "w", encoding="utf-8") as fh:
        fh.write(key)
    return key


app.config.update(
    SECRET_KEY=_load_secret_key(),
    DATABASE=os.environ.get("DATABASE_PATH", os.path.join(app.instance_path, "app.db")),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("SESSION_COOKIE_SECURE", "0") == "1",
    PERMANENT_SESSION_LIFETIME=timedelta(hours=8),
)

USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,32}$")
MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 128
ROLE_USER = "user"
ROLE_ADMIN = "admin"

# Used to equalise timing when a username does not exist (prevents user enumeration).
_DUMMY_HASH = generate_password_hash(secrets.token_hex(16))


# ---------------------------------------------------------------------------
# Database (persistent SQLite file)
# ---------------------------------------------------------------------------

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    username      TEXT    NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT    NOT NULL,
    role          TEXT    NOT NULL DEFAULT 'user' CHECK (role IN ('user', 'admin')),
    created_at    TEXT    NOT NULL,
    updated_at    TEXT    NOT NULL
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
    db_dir = os.path.dirname(os.path.abspath(app.config["DATABASE"]))
    os.makedirs(db_dir, exist_ok=True)
    with sqlite3.connect(app.config["DATABASE"]) as conn:
        conn.executescript(SCHEMA)


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def get_user_by_username(username):
    return get_db().execute(
        "SELECT * FROM users WHERE username = ?", (username,)
    ).fetchone()


def get_user_by_id(user_id):
    return get_db().execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()


def create_account(username, password, role=ROLE_USER):
    """Insert a new account. Returns True on success, False if the username is taken."""
    db = get_db()
    now = _now()
    try:
        db.execute(
            "INSERT INTO users (username, password_hash, role, created_at, updated_at)"
            " VALUES (?, ?, ?, ?, ?)",
            (username, generate_password_hash(password), role, now, now),
        )
        db.commit()
    except sqlite3.IntegrityError:
        return False
    return True


def set_password(user_id, password):
    db = get_db()
    db.execute(
        "UPDATE users SET password_hash = ?, updated_at = ? WHERE id = ?",
        (generate_password_hash(password), _now(), user_id),
    )
    db.commit()


def verify_credentials(username, password, role):
    """Return the user row if the credentials are valid for the given role."""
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
# Validation
# ---------------------------------------------------------------------------

def validate_username(username):
    if not username:
        return "Username is required."
    if not USERNAME_RE.match(username):
        return ("Username must be 3-32 characters and contain only letters, "
                "numbers, '.', '_' or '-'.")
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


# ---------------------------------------------------------------------------
# Sessions, CSRF and access control
# ---------------------------------------------------------------------------

def get_csrf_token():
    token = session.get("_csrf_token")
    if not token:
        token = secrets.token_urlsafe(32)
        session["_csrf_token"] = token
    return token


app.jinja_env.globals["csrf_token"] = get_csrf_token


@app.before_request
def load_user_and_check_csrf():
    g.user = None
    user_id = session.get("user_id")
    if user_id is not None:
        user = get_user_by_id(user_id)
        # Drop sessions for deleted accounts or accounts whose role changed.
        if user is None or user["role"] != session.get("role"):
            session.clear()
        else:
            g.user = user

    if request.method == "POST":
        sent = request.form.get("csrf_token", "")
        expected = session.get("_csrf_token", "")
        if not expected or not secrets.compare_digest(sent, expected):
            abort(400, description="Invalid or missing CSRF token. Please reload the page and try again.")


def login_session(user):
    session.clear()  # prevent session fixation
    session.permanent = True
    session["user_id"] = user["id"]
    session["role"] = user["role"]
    get_csrf_token()


def role_required(role):
    def decorator(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if g.user is None:
                flash("Please log in to continue.", "error")
                target = "admin_login" if role == ROLE_ADMIN else "login"
                return redirect(url_for(target))
            if g.user["role"] != role:
                abort(403)
            return view(*args, **kwargs)
        return wrapped
    return decorator


@app.after_request
def set_security_headers(response):
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "same-origin")
    if g.get("user") is not None:
        response.headers["Cache-Control"] = "no-store"
    return response


def home_for(user):
    return url_for("admin" if user["role"] == ROLE_ADMIN else "user")


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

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
        if error is None and not create_account(username, password, ROLE_USER):
            error = "That username is already taken."

        if error:
            flash(error, "error")
            return render_template("create_user.html", username=username), 400

        flash("Account created. You can now log in.", "success")
        return redirect(url_for("login"))

    return render_template("create_user.html")


@app.route("/login", methods=["POST", "GET"])
def login():
    if g.user is not None:
        return redirect(home_for(g.user))
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = verify_credentials(username, password, ROLE_USER)
        if user is None:
            return render_template(
                "login.html", error="Invalid username or password.", username=username
            ), 401
        login_session(user)
        return redirect(url_for("user"))
    return render_template("login.html")


@app.route("/admin_login", methods=["POST", "GET"])
def admin_login():
    if g.user is not None:
        return redirect(home_for(g.user))
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = verify_credentials(username, password, ROLE_ADMIN)
        if user is None:
            return render_template(
                "admin_login.html", error="Invalid admin username or password.", username=username
            ), 401
        login_session(user)
        return redirect(url_for("admin"))
    return render_template("admin_login.html")


@app.route("/logout", methods=["POST"])
def logout():
    was_admin = g.user is not None and g.user["role"] == ROLE_ADMIN
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("admin_login" if was_admin else "index"))


@app.route("/user", methods=["GET"])
@role_required(ROLE_USER)
def user():
    return render_template("user.html", username=g.user["username"], account=g.user)


@app.route("/admin", methods=["GET"])
@role_required(ROLE_ADMIN)
def admin():
    user_count = get_db().execute(
        "SELECT COUNT(*) FROM users WHERE role = ?", (ROLE_USER,)
    ).fetchone()[0]
    return render_template("admin.html", username=g.user["username"], user_count=user_count)


@app.route("/reset_password", methods=["POST", "GET"])
@role_required(ROLE_ADMIN)
def reset_password():
    users = get_db().execute(
        "SELECT username FROM users WHERE role = ? ORDER BY username COLLATE NOCASE",
        (ROLE_USER,),
    ).fetchall()

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        confirm = request.form.get("confirm_password", "")

        target = get_user_by_username(username) if username else None
        error = None
        if target is None or target["role"] != ROLE_USER:
            error = "No user account with that username exists."
        else:
            error = validate_password(password, confirm)

        if error:
            flash(error, "error")
            return render_template("reset_panel.html", users=users, username=username), 400

        set_password(target["id"], password)
        app.logger.info("Admin %s reset password for user %s", g.user["username"], target["username"])
        flash(f"Password for '{target['username']}' has been reset.", "success")
        return redirect(url_for("reset_password"))

    return render_template("reset_panel.html", users=users)


@app.errorhandler(400)
@app.errorhandler(403)
@app.errorhandler(404)
@app.errorhandler(405)
def http_error(err):
    return render_template("error.html", error=err), err.code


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
    """Create an admin account."""
    init_db()
    username = username.strip()
    error = validate_username(username) or validate_password(password, password)
    if error:
        raise click.ClickException(error)
    if not create_account(username, password, ROLE_ADMIN):
        raise click.ClickException("That username is already taken.")
    click.echo(f"Admin '{username}' created.")


def bootstrap_admin_from_env():
    """Optionally create an admin from ADMIN_USERNAME / ADMIN_PASSWORD on startup."""
    username = os.environ.get("ADMIN_USERNAME", "").strip()
    password = os.environ.get("ADMIN_PASSWORD", "")
    with app.app_context():
        if not username or not password:
            has_admin = get_db().execute(
                "SELECT 1 FROM users WHERE role = ? LIMIT 1", (ROLE_ADMIN,)
            ).fetchone()
            if not has_admin:
                print(" * No admin account exists yet. Create one with:"
                      "  flask --app app create-admin")
            return
        if get_user_by_username(username) is not None:
            return
        error = validate_username(username) or validate_password(password, password)
        if error:
            app.logger.warning("ADMIN_USERNAME/ADMIN_PASSWORD rejected: %s", error)
            return
        create_account(username, password, ROLE_ADMIN)
        app.logger.info("Bootstrapped admin account '%s' from environment.", username)


# Ensure the schema exists whenever the app is imported/started.
init_db()
bootstrap_admin_from_env()


if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")
