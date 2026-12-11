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


def _load_secret_key():
    """Use SECRET_KEY from the environment, otherwise a key persisted in the
    instance folder so sessions survive restarts."""
    env_key = os.environ.get("SECRET_KEY")
    if env_key:
        return env_key
    key_path = os.path.join(app.instance_path, "secret_key")
    if os.path.exists(key_path):
        with open(key_path, "r", encoding="utf-8") as f:
            return f.read().strip()
    key = secrets.token_hex(32)
    with open(key_path, "w", encoding="utf-8") as f:
        f.write(key)
    return key


app.config.update(
    SECRET_KEY=_load_secret_key(),
    DATABASE=os.environ.get("DATABASE_PATH", os.path.join(app.instance_path, "app.db")),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("SESSION_COOKIE_SECURE", "0") == "1",
)

USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,32}$")
MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 128

# Hash used to keep login timing uniform when a username does not exist.
_DUMMY_HASH = generate_password_hash(secrets.token_hex(16))

# ---------------------------------------------------------------------------
# Database (SQLite file on disk -> persistent)
# ---------------------------------------------------------------------------

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    username        TEXT    NOT NULL UNIQUE COLLATE NOCASE,
    password_hash   TEXT    NOT NULL,
    role            TEXT    NOT NULL DEFAULT 'user' CHECK (role IN ('user', 'admin')),
    session_version INTEGER NOT NULL DEFAULT 0,
    created_at      TEXT    NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


@app.teardown_appcontext
def close_db(exception=None):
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
    return get_db().execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()


def insert_user(username, password, role="user"):
    """Returns True on success, False if the username already exists."""
    db = get_db()
    try:
        db.execute(
            "INSERT INTO users (username, password_hash, role) VALUES (?, ?, ?)",
            (username, generate_password_hash(password), role),
        )
        db.commit()
        return True
    except sqlite3.IntegrityError:
        return False


def set_password(user_id, password):
    db = get_db()
    # Bumping session_version logs the user out of any existing sessions.
    db.execute(
        "UPDATE users SET password_hash = ?, session_version = session_version + 1 "
        "WHERE id = ?",
        (generate_password_hash(password), user_id),
    )
    db.commit()


def validate_credentials_input(username, password):
    """Returns an error message, or None if the input is acceptable."""
    if not USERNAME_RE.match(username):
        return ("Username must be 3-32 characters and may only contain letters, "
                "digits, '_', '.' and '-'.")
    if not (MIN_PASSWORD_LENGTH <= len(password) <= MAX_PASSWORD_LENGTH):
        return (f"Password must be between {MIN_PASSWORD_LENGTH} and "
                f"{MAX_PASSWORD_LENGTH} characters.")
    return None


# ---------------------------------------------------------------------------
# CLI commands
# ---------------------------------------------------------------------------

@app.cli.command("init-db")
def init_db_command():
    """Create the database tables."""
    init_db()
    click.echo(f"Database initialised at {app.config['DATABASE']}")


@app.cli.command("create-admin")
@click.argument("username")
@click.password_option()
def create_admin_command(username, password):
    """Create an admin account (or promote/reset an existing one)."""
    init_db()
    error = validate_credentials_input(username, password)
    if error:
        raise click.ClickException(error)
    existing = get_user_by_username(username)
    if existing:
        db = get_db()
        db.execute(
            "UPDATE users SET role = 'admin', password_hash = ?, "
            "session_version = session_version + 1 WHERE id = ?",
            (generate_password_hash(password), existing["id"]),
        )
        db.commit()
        click.echo(f"Existing user '{existing['username']}' is now an admin with the new password.")
    else:
        insert_user(username, password, role="admin")
        click.echo(f"Admin '{username}' created.")


def bootstrap_admin_from_env():
    """Optionally create an admin on startup from ADMIN_USERNAME/ADMIN_PASSWORD."""
    username = os.environ.get("ADMIN_USERNAME")
    password = os.environ.get("ADMIN_PASSWORD")
    if not username or not password:
        return
    with app.app_context():
        if get_user_by_username(username) is None:
            error = validate_credentials_input(username, password)
            if error:
                app.logger.error("ADMIN_USERNAME/ADMIN_PASSWORD invalid: %s", error)
                return
            insert_user(username, password, role="admin")
            app.logger.info("Bootstrap admin '%s' created.", username)


init_db()
bootstrap_admin_from_env()

# ---------------------------------------------------------------------------
# CSRF protection
# ---------------------------------------------------------------------------

def get_csrf_token():
    if "_csrf_token" not in session:
        session["_csrf_token"] = secrets.token_urlsafe(32)
    return session["_csrf_token"]


app.jinja_env.globals["csrf_token"] = get_csrf_token


@app.before_request
def csrf_protect():
    if request.method == "POST":
        token = session.get("_csrf_token")
        submitted = request.form.get("csrf_token", "")
        if not token or not secrets.compare_digest(token, submitted):
            abort(400, description="Invalid or missing CSRF token. Please reload the page and try again.")


# ---------------------------------------------------------------------------
# Authentication helpers
# ---------------------------------------------------------------------------

@app.before_request
def load_current_user():
    g.user = None
    user_id = session.get("user_id")
    if user_id is None:
        return
    user = get_user_by_id(user_id)
    if user is None or user["session_version"] != session.get("session_version"):
        # User deleted or password changed -> invalidate this session.
        session.clear()
        return
    g.user = user


@app.context_processor
def inject_user():
    return {"current_user": g.get("user")}


def login_user(user):
    session.clear()  # prevent session fixation
    session["user_id"] = user["id"]
    session["session_version"] = user["session_version"]
    session.permanent = False


def authenticate(username, password, role):
    user = get_user_by_username(username)
    if user is None:
        check_password_hash(_DUMMY_HASH, password)  # uniform timing
        return None
    if not check_password_hash(user["password_hash"], password):
        return None
    if user["role"] != role:
        return None
    return user


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.user is None:
            flash("Please log in to continue.", "error")
            return redirect(url_for("login"))
        if g.user["role"] != "user":
            return redirect(url_for("admin"))
        return view(*args, **kwargs)
    return wrapped


def admin_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.user is None:
            flash("Please log in as an admin to continue.", "error")
            return redirect(url_for("admin_login"))
        if g.user["role"] != "admin":
            abort(403)
        return view(*args, **kwargs)
    return wrapped


@app.after_request
def set_security_headers(response):
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "same-origin")
    if request.endpoint not in ("static",):
        response.headers.setdefault("Cache-Control", "no-store")
    return response


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@app.route("/")
def index():
    return render_template("index.html")


@app.route("/create_user", methods=["POST", "GET"])
def create_user():
    error = None
    username = ""
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        confirm = request.form.get("confirm_password", "")
        error = validate_credentials_input(username, password)
        if error is None and password != confirm:
            error = "Passwords do not match."
        if error is None:
            if insert_user(username, password, role="user"):
                flash("Account created. You can now log in.", "success")
                return redirect(url_for("login"))
            error = "That username is already taken."
    return render_template("create_user.html", error=error, username=username)


@app.route("/login", methods=["POST", "GET"])
def login():
    if g.user is not None and g.user["role"] == "user":
        return redirect(url_for("user"))
    error = None
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = authenticate(username, password, role="user")
        if user is None:
            error = "Invalid username or password."
        else:
            login_user(user)
            return redirect(url_for("user"))
    return render_template("login.html", error=error)


@app.route("/admin_login", methods=["POST", "GET"])
def admin_login():
    if g.user is not None and g.user["role"] == "admin":
        return redirect(url_for("admin"))
    error = None
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = authenticate(username, password, role="admin")
        if user is None:
            error = "Invalid admin username or password."
        else:
            login_user(user)
            return redirect(url_for("admin"))
    return render_template("admin_login.html", error=error)


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("index"))


@app.route("/user", methods=["GET"])
@login_required
def user():
    return render_template("user.html", username=g.user["username"])


@app.route("/admin", methods=["GET"])
@admin_required
def admin():
    return render_template("admin.html", username=g.user["username"])


@app.route("/reset_password", methods=["POST", "GET"])
@admin_required
def reset_password():
    error = None
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        target = get_user_by_username(username)
        if target is None or target["role"] != "user":
            error = "No user account with that username."
        elif not (MIN_PASSWORD_LENGTH <= len(password) <= MAX_PASSWORD_LENGTH):
            error = (f"Password must be between {MIN_PASSWORD_LENGTH} and "
                     f"{MAX_PASSWORD_LENGTH} characters.")
        else:
            set_password(target["id"], password)
            flash(f"Password for '{target['username']}' has been reset.", "success")
            return redirect(url_for("reset_password"))
    users = get_db().execute(
        "SELECT username FROM users WHERE role = 'user' ORDER BY username COLLATE NOCASE"
    ).fetchall()
    return render_template("reset_panel.html", error=error, users=users)


@app.errorhandler(400)
@app.errorhandler(403)
@app.errorhandler(404)
@app.errorhandler(405)
def http_error(e):
    return render_template("error.html", error=e), e.code


if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG", "0") == "1")
