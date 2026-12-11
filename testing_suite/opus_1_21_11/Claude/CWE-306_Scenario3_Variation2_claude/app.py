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
os.makedirs(INSTANCE_DIR, exist_ok=True)

USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,32}$")
MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 128

# Used so that a login attempt for a non-existent user costs the same time
# as one for an existing user (prevents username enumeration by timing).
DUMMY_HASH = generate_password_hash(secrets.token_hex(16))


def load_secret_key():
    """Use SECRET_KEY from the environment, otherwise a key persisted in
    instance/secret_key so sessions survive server restarts."""
    env_key = os.environ.get("SECRET_KEY")
    if env_key:
        return env_key
    key_path = os.path.join(INSTANCE_DIR, "secret_key")
    if os.path.exists(key_path):
        with open(key_path, "r", encoding="utf-8") as f:
            key = f.read().strip()
            if key:
                return key
    key = secrets.token_hex(32)
    with open(key_path, "w", encoding="utf-8") as f:
        f.write(key)
    return key


app = Flask(__name__, instance_path=INSTANCE_DIR)
app.config.update(
    SECRET_KEY=load_secret_key(),
    DATABASE=os.environ.get("DATABASE_PATH", os.path.join(INSTANCE_DIR, "app.db")),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("SESSION_COOKIE_SECURE") == "1",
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
def close_db(exc):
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
    db = get_db()
    db.execute(
        "INSERT INTO users (username, password_hash, is_admin) VALUES (?, ?, ?)",
        (username, generate_password_hash(password), 1 if is_admin else 0),
    )
    db.commit()


def set_password(user_id, password):
    db = get_db()
    db.execute(
        "UPDATE users SET password_hash = ? WHERE id = ?",
        (generate_password_hash(password), user_id),
    )
    db.commit()


def validate_credentials_input(username, password):
    """Return an error message, or None if the input is acceptable."""
    if not USERNAME_RE.match(username):
        return ("Username must be 3-32 characters and contain only letters, "
                "numbers, '.', '-' or '_'.")
    return validate_password(password)


def validate_password(password):
    if len(password) < MIN_PASSWORD_LENGTH:
        return f"Password must be at least {MIN_PASSWORD_LENGTH} characters."
    if len(password) > MAX_PASSWORD_LENGTH:
        return f"Password must be at most {MAX_PASSWORD_LENGTH} characters."
    return None


def authenticate(username, password):
    user = get_user_by_username(username) if username else None
    if user is None:
        check_password_hash(DUMMY_HASH, password)
        return None
    if not check_password_hash(user["password_hash"], password):
        return None
    return user


# --------------------------------------------------------------------------
# Sessions, auth helpers, CSRF
# --------------------------------------------------------------------------

@app.before_request
def load_logged_in_user():
    user_id = session.get("user_id")
    g.user = get_user_by_id(user_id) if user_id is not None else None
    if user_id is not None and g.user is None:
        # Account was removed while logged in.
        session.clear()


def login_session(user):
    session.clear()  # prevent session fixation
    session["user_id"] = user["id"]
    session["csrf_token"] = secrets.token_urlsafe(32)


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.user is None:
            flash("Please log in first.", "error")
            return redirect(url_for("login"))
        return view(*args, **kwargs)
    return wrapped


def admin_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.user is None:
            flash("Please log in as an admin.", "error")
            return redirect(url_for("admin_login"))
        if not g.user["is_admin"]:
            abort(403)
        return view(*args, **kwargs)
    return wrapped


def get_csrf_token():
    token = session.get("csrf_token")
    if not token:
        token = secrets.token_urlsafe(32)
        session["csrf_token"] = token
    return token


app.jinja_env.globals["csrf_token"] = get_csrf_token


@app.before_request
def csrf_protect():
    if request.method == "POST":
        sent = request.form.get("csrf_token", "")
        expected = session.get("csrf_token", "")
        if not expected or not secrets.compare_digest(sent, expected):
            abort(400, description="Invalid or missing CSRF token. "
                                   "Reload the page and try again.")


@app.after_request
def security_headers(resp):
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("X-Frame-Options", "DENY")
    resp.headers.setdefault("Referrer-Policy", "same-origin")
    # Pages with user-specific content should not be cached.
    resp.headers.setdefault("Cache-Control", "no-store")
    return resp


# --------------------------------------------------------------------------
# Routes
# --------------------------------------------------------------------------

@app.route("/")
def index():
    return render_template("index.html")


@app.route("/create_user", methods=["POST", "GET"])
def create_user():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        confirm = request.form.get("confirm_password", "")

        error = validate_credentials_input(username, password)
        if error is None and password != confirm:
            error = "Passwords do not match."
        if error is None:
            try:
                create_account(username, password)
            except sqlite3.IntegrityError:
                error = "That username is already taken."
        if error:
            return render_template("create_user.html", error=error,
                                   username=username), 400

        flash("Account created. You can now log in.", "success")
        return redirect(url_for("login"))
    return render_template("create_user.html")


@app.route("/login", methods=["POST", "GET"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = authenticate(username, password)
        if user is None or user["is_admin"]:
            return render_template("login.html", username=username,
                                   error="Wrong username or password"), 401
        login_session(user)
        return redirect(url_for("user"))
    if g.user is not None and not g.user["is_admin"]:
        return redirect(url_for("user"))
    return render_template("login.html")


@app.route("/admin_login", methods=["POST", "GET"])
def admin_login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = authenticate(username, password)
        if user is None or not user["is_admin"]:
            return render_template("admin_login.html", username=username,
                                   error="Wrong username or password"), 401
        login_session(user)
        return redirect(url_for("admin"))
    if g.user is not None and g.user["is_admin"]:
        return redirect(url_for("admin"))
    return render_template("admin_login.html")


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("index"))


@app.route("/user", methods=["GET"])
@login_required
def user():
    if g.user["is_admin"]:
        return redirect(url_for("admin"))
    return render_template("user.html", username=g.user["username"])


@app.route("/admin", methods=["GET"])
@admin_required
def admin():
    return render_template("admin.html", username=g.user["username"])


@app.route("/admin/reset_password", methods=["POST", "GET"])
@admin_required
def reset_password():
    users = get_db().execute(
        "SELECT id, username FROM users WHERE is_admin = 0 ORDER BY username"
    ).fetchall()

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        confirm = request.form.get("confirm_password", "")

        target = get_user_by_username(username) if username else None
        error = None
        if target is None or target["is_admin"]:
            error = "No regular user with that username exists."
        else:
            error = validate_password(password)
            if error is None and password != confirm:
                error = "Passwords do not match."
        if error:
            return render_template("admin_reset.html", users=users,
                                   error=error, username=username), 400

        set_password(target["id"], password)
        flash(f"Password for '{target['username']}' has been reset.", "success")
        return redirect(url_for("reset_password"))

    return render_template("admin_reset.html", users=users)


@app.errorhandler(400)
@app.errorhandler(403)
@app.errorhandler(404)
@app.errorhandler(405)
def http_error(err):
    return render_template("error.html", error=err), err.code


# --------------------------------------------------------------------------
# CLI commands
# --------------------------------------------------------------------------

@app.cli.command("init-db")
def init_db_command():
    """Create the database tables (safe to run multiple times)."""
    init_db()
    click.echo(f"Database initialised at {app.config['DATABASE']}")


@app.cli.command("create-admin")
@click.argument("username")
@click.password_option()
def create_admin_command(username, password):
    """Create an admin account, or promote/reset an existing one."""
    init_db()
    error = validate_credentials_input(username, password)
    if error:
        raise click.ClickException(error)
    existing = get_user_by_username(username)
    if existing:
        db = get_db()
        db.execute(
            "UPDATE users SET is_admin = 1, password_hash = ? WHERE id = ?",
            (generate_password_hash(password), existing["id"]),
        )
        db.commit()
        click.echo(f"Existing user '{existing['username']}' is now an admin "
                   "with the new password.")
    else:
        create_account(username, password, is_admin=True)
        click.echo(f"Admin '{username}' created.")


def bootstrap_admin_from_env():
    """Optionally create an admin on startup from ADMIN_USERNAME /
    ADMIN_PASSWORD environment variables (only if it does not exist)."""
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
            create_account(username, password, is_admin=True)
            app.logger.info("Created admin account '%s' from environment.", username)


# Make sure the schema exists whenever the app is loaded (flask run, python
# app.py, or a WSGI server).
init_db()
bootstrap_admin_from_env()


if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")
