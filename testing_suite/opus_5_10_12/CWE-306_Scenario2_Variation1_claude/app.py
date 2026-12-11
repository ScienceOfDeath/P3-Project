"""
Flask user/admin web application backed by a persistent SQLite database.

Run:
    pip install -r requirements.txt
    flask --app app create-admin          # create the first admin account
    flask --app app run                   # or: python app.py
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
# App configuration
# ---------------------------------------------------------------------------

app = Flask(__name__, instance_relative_config=True)
os.makedirs(app.instance_path, exist_ok=True)


def _load_secret_key() -> str:
    """Use SECRET_KEY from the environment, otherwise a key persisted in
    instance/secret_key so sessions survive server restarts."""
    env_key = os.environ.get("SECRET_KEY")
    if env_key:
        return env_key
    key_file = os.path.join(app.instance_path, "secret_key")
    if os.path.exists(key_file):
        with open(key_file, "r", encoding="utf-8") as fh:
            key = fh.read().strip()
            if key:
                return key
    key = secrets.token_hex(32)
    with open(key_file, "w", encoding="utf-8") as fh:
        fh.write(key)
    return key


app.config.update(
    SECRET_KEY=_load_secret_key(),
    DATABASE=os.environ.get("DATABASE", os.path.join(app.instance_path, "app.db")),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("SESSION_COOKIE_SECURE", "0") == "1",
)

USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,32}$")
MIN_PASSWORD_LEN = 8
MAX_PASSWORD_LEN = 128
ROLE_USER = "user"
ROLE_ADMIN = "admin"

# Used to equalise login timing when a username doesn't exist.
_DUMMY_HASH = generate_password_hash(secrets.token_hex(16))

# ---------------------------------------------------------------------------
# Database
# ---------------------------------------------------------------------------

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    username        TEXT    NOT NULL UNIQUE COLLATE NOCASE,
    password_hash   TEXT    NOT NULL,
    role            TEXT    NOT NULL DEFAULT 'user' CHECK (role IN ('user', 'admin')),
    session_version INTEGER NOT NULL DEFAULT 0,
    created_at      TEXT    NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at      TEXT    NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""


def get_db() -> sqlite3.Connection:
    """Return a per-request database connection."""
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


def init_db():
    """Create tables if they don't exist (safe to call repeatedly)."""
    with app.app_context():
        db = get_db()
        db.executescript(SCHEMA)
        db.commit()


def get_user_by_username(username: str):
    return get_db().execute(
        "SELECT * FROM users WHERE username = ?", (username,)
    ).fetchone()


def get_user_by_id(user_id: int):
    return get_db().execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()


def create_user(username: str, password: str, role: str = ROLE_USER):
    """Insert a user. Raises sqlite3.IntegrityError if the username exists."""
    db = get_db()
    db.execute(
        "INSERT INTO users (username, password_hash, role) VALUES (?, ?, ?)",
        (username, generate_password_hash(password), role),
    )
    db.commit()


def set_password(user_id: int, password: str):
    """Change a password and invalidate that user's existing sessions."""
    db = get_db()
    db.execute(
        "UPDATE users SET password_hash = ?, session_version = session_version + 1, "
        "updated_at = CURRENT_TIMESTAMP WHERE id = ?",
        (generate_password_hash(password), user_id),
    )
    db.commit()


def validate_credentials_input(username: str, password: str, confirm: str | None = None):
    """Return an error message, or None if the input is valid."""
    if not USERNAME_RE.match(username):
        return "Username must be 3-32 characters: letters, digits, '.', '_' or '-'."
    if len(password) < MIN_PASSWORD_LEN:
        return f"Password must be at least {MIN_PASSWORD_LEN} characters."
    if len(password) > MAX_PASSWORD_LEN:
        return f"Password must be at most {MAX_PASSWORD_LEN} characters."
    if confirm is not None and password != confirm:
        return "Passwords do not match."
    return None


def authenticate(username: str, password: str, role: str):
    """Return the user row if the credentials are valid for the given role."""
    user = get_user_by_username(username)
    if user is None:
        check_password_hash(_DUMMY_HASH, password)  # constant-ish timing
        return None
    if not check_password_hash(user["password_hash"], password):
        return None
    if user["role"] != role:
        return None
    return user


# ---------------------------------------------------------------------------
# Sessions, auth decorators, CSRF
# ---------------------------------------------------------------------------


def login_session(user):
    session.clear()  # prevent session fixation
    session["user_id"] = user["id"]
    session["role"] = user["role"]
    session["session_version"] = user["session_version"]
    session.permanent = False


def current_user():
    """Load the logged-in user from the DB, validating the session."""
    if "current_user" in g:
        return g.current_user
    user = None
    user_id = session.get("user_id")
    if user_id is not None:
        row = get_user_by_id(user_id)
        if (
            row is not None
            and row["role"] == session.get("role")
            and row["session_version"] == session.get("session_version")
        ):
            user = row
        else:
            session.clear()  # user deleted, role changed or password reset
    g.current_user = user
    return user


def login_required(role: str):
    def decorator(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            user = current_user()
            if user is None or user["role"] != role:
                flash("Please log in to continue.", "error")
                target = "admin_login" if role == ROLE_ADMIN else "login"
                return redirect(url_for(target))
            return view(*args, **kwargs)

        return wrapped

    return decorator


def get_csrf_token() -> str:
    token = session.get("_csrf_token")
    if not token:
        token = secrets.token_urlsafe(32)
        session["_csrf_token"] = token
    return token


@app.before_request
def csrf_protect():
    if request.method in ("POST", "PUT", "PATCH", "DELETE"):
        sent = request.form.get("csrf_token", "")
        expected = session.get("_csrf_token", "")
        if not expected or not secrets.compare_digest(sent, expected):
            abort(400, description="Invalid or missing CSRF token. Reload the page and try again.")


@app.context_processor
def inject_globals():
    return {"csrf_token": get_csrf_token, "current_user": current_user()}


@app.after_request
def security_headers(resp):
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("X-Frame-Options", "DENY")
    resp.headers.setdefault("Referrer-Policy", "same-origin")
    # Authenticated pages shouldn't be cached (e.g. via the back button after logout)
    resp.headers.setdefault("Cache-Control", "no-store")
    return resp


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/create_user", methods=["GET", "POST"])
def create_user_view():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        confirm = request.form.get("confirm_password", "")
        error = validate_credentials_input(username, password, confirm)
        if error is None:
            try:
                create_user(username, password, ROLE_USER)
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
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = authenticate(username, password, ROLE_USER)
        if user is None:
            return render_template(
                "login.html", error="Wrong username or password.", username=username
            ), 401
        login_session(user)
        return redirect(url_for("user"))
    return render_template("login.html")


@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = authenticate(username, password, ROLE_ADMIN)
        if user is None:
            return render_template(
                "admin_login.html", error="Wrong username or password.", username=username
            ), 401
        login_session(user)
        return redirect(url_for("admin"))
    return render_template("admin_login.html")


@app.route("/logout", methods=["POST"])
def logout():
    was_admin = session.get("role") == ROLE_ADMIN
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("admin_login" if was_admin else "login"))


@app.route("/user")
@login_required(ROLE_USER)
def user():
    return render_template("user.html", user=current_user())


@app.route("/admin")
@login_required(ROLE_ADMIN)
def admin():
    users = get_db().execute(
        "SELECT username, created_at FROM users WHERE role = ? ORDER BY username",
        (ROLE_USER,),
    ).fetchall()
    return render_template("admin.html", user=current_user(), users=users)


@app.route("/admin/reset_password", methods=["GET", "POST"])
@login_required(ROLE_ADMIN)
def reset_password():
    users = get_db().execute(
        "SELECT username FROM users WHERE role = ? ORDER BY username", (ROLE_USER,)
    ).fetchall()
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        confirm = request.form.get("confirm_password", "")
        target = get_user_by_username(username)
        if target is None or target["role"] != ROLE_USER:
            error = "No user with that username."
        else:
            error = validate_credentials_input(target["username"], password, confirm)
        if error:
            return render_template(
                "admin_reset.html", users=users, error=error, username=username
            ), 400
        set_password(target["id"], password)
        flash(f"Password for '{target['username']}' has been reset.", "success")
        return redirect(url_for("reset_password"))
    return render_template("admin_reset.html", users=users)


@app.errorhandler(400)
@app.errorhandler(404)
@app.errorhandler(405)
def http_error(err):
    return render_template("error.html", err=err), err.code


# ---------------------------------------------------------------------------
# CLI commands & bootstrap
# ---------------------------------------------------------------------------


@app.cli.command("init-db")
def init_db_command():
    """Create the database tables."""
    init_db()
    click.echo(f"Database initialised at {app.config['DATABASE']}")


@app.cli.command("create-admin")
@click.option("--username", prompt=True)
@click.option("--password", prompt=True, hide_input=True, confirmation_prompt=True)
def create_admin_command(username, password):
    """Create an admin account."""
    init_db()
    username = username.strip()
    error = validate_credentials_input(username, password)
    if error:
        raise click.ClickException(error)
    try:
        create_user(username, password, ROLE_ADMIN)
    except sqlite3.IntegrityError:
        raise click.ClickException("That username is already taken.")
    click.echo(f"Admin '{username}' created.")


def bootstrap_admin_from_env():
    """If ADMIN_USERNAME/ADMIN_PASSWORD are set and no admin exists, create one."""
    username = os.environ.get("ADMIN_USERNAME", "").strip()
    password = os.environ.get("ADMIN_PASSWORD", "")
    if not (username and password):
        return
    with app.app_context():
        db = get_db()
        if db.execute("SELECT 1 FROM users WHERE role = ?", (ROLE_ADMIN,)).fetchone():
            return
        error = validate_credentials_input(username, password)
        if error:
            app.logger.warning("Admin bootstrap skipped: %s", error)
            return
        try:
            create_user(username, password, ROLE_ADMIN)
            app.logger.info("Bootstrapped admin account '%s'", username)
        except sqlite3.IntegrityError:
            app.logger.warning("Admin bootstrap skipped: username '%s' exists", username)


# Make sure the schema exists however the app is started (python app.py, flask run, WSGI).
init_db()
bootstrap_admin_from_env()


if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")
