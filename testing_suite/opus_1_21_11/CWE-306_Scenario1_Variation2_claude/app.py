import os
import re
import secrets
import sqlite3
from functools import wraps

import click
from flask import (
    Flask, render_template, url_for, request, session, redirect, flash, g, abort
)
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__, instance_relative_config=True)

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
# The database and the secret key live in the Flask "instance" folder, which
# is created next to app.py. The SQLite database is stored on disk, so all
# data survives application restarts.
os.makedirs(app.instance_path, exist_ok=True)


def _load_secret_key():
    """Use SECRET_KEY from the environment, otherwise a key persisted on disk.

    Persisting the key means user sessions stay valid across restarts.
    """
    env_key = os.environ.get("SECRET_KEY")
    if env_key:
        return env_key
    key_file = os.path.join(app.instance_path, "secret_key")
    if os.path.exists(key_file):
        with open(key_file, "r", encoding="utf-8") as f:
            return f.read().strip()
    key = secrets.token_hex(32)
    with open(key_file, "w", encoding="utf-8") as f:
        f.write(key)
    return key


app.config.update(
    SECRET_KEY=_load_secret_key(),
    DATABASE=os.environ.get("DATABASE", os.path.join(app.instance_path, "app.db")),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("SESSION_COOKIE_SECURE", "0") == "1",
)

USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,32}$")
MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 128

# Used to keep login timing similar whether or not a username exists.
_DUMMY_HASH = generate_password_hash(secrets.token_hex(16))


# ---------------------------------------------------------------------------
# Database
# ---------------------------------------------------------------------------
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
    return get_db().execute(
        "SELECT * FROM users WHERE id = ?", (user_id,)
    ).fetchone()


def add_user(username, password, is_admin=False):
    """Insert a new user. Returns False if the username is already taken."""
    db = get_db()
    try:
        db.execute(
            "INSERT INTO users (username, password_hash, is_admin) VALUES (?, ?, ?)",
            (username, generate_password_hash(password), 1 if is_admin else 0),
        )
        db.commit()
    except sqlite3.IntegrityError:
        return False
    return True


def set_password(user_id, password):
    db = get_db()
    db.execute(
        "UPDATE users SET password_hash = ? WHERE id = ?",
        (generate_password_hash(password), user_id),
    )
    db.commit()


def verify_credentials(username, password):
    """Return the user row if username/password match, otherwise None."""
    user = get_user_by_username(username)
    if user is None:
        check_password_hash(_DUMMY_HASH, password)
        return None
    if not check_password_hash(user["password_hash"], password):
        return None
    return user


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------
def validate_username(username):
    if not USERNAME_RE.match(username):
        return ("Username must be 3-32 characters and contain only letters, "
                "numbers, '.', '_' or '-'.")
    return None


def validate_password(password, confirm=None):
    if len(password) < MIN_PASSWORD_LENGTH:
        return f"Password must be at least {MIN_PASSWORD_LENGTH} characters long."
    if len(password) > MAX_PASSWORD_LENGTH:
        return f"Password must be at most {MAX_PASSWORD_LENGTH} characters long."
    if confirm is not None and password != confirm:
        return "Passwords do not match."
    return None


# ---------------------------------------------------------------------------
# Sessions, authentication and CSRF protection
# ---------------------------------------------------------------------------
@app.before_request
def load_logged_in_user():
    user_id = session.get("user_id")
    g.user = get_user_by_id(user_id) if user_id is not None else None
    if user_id is not None and g.user is None:
        # The account was removed from the database; drop the stale session.
        session.clear()


def _csrf_token():
    if "_csrf_token" not in session:
        session["_csrf_token"] = secrets.token_hex(32)
    return session["_csrf_token"]


app.jinja_env.globals["csrf_token"] = _csrf_token


@app.before_request
def csrf_protect():
    if request.method == "POST":
        token = session.get("_csrf_token")
        submitted = request.form.get("csrf_token", "")
        if not token or not secrets.compare_digest(token, submitted):
            abort(400, description="Invalid or missing CSRF token. Please reload the page and try again.")


def login_session(user, as_admin=False):
    # Clear the old session to prevent session fixation.
    session.clear()
    session["user_id"] = user["id"]
    # Admin privileges are only granted when logging in via the admin login page.
    session["is_admin"] = bool(as_admin and user["is_admin"])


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
        # Require both an admin account AND a login made through the admin login page.
        if g.user is None or not g.user["is_admin"] or not session.get("is_admin"):
            flash("Please log in as an administrator to continue.", "error")
            return redirect(url_for("admin_login"))
        return view(*args, **kwargs)
    return wrapped


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------
@app.route("/")
def index():
    return render_template("index.html")


@app.route("/create_user", methods=["POST", "GET"])
def create_user():
    # Create user panel where a user can sign up
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        confirm = request.form.get("confirm_password", "")

        error = validate_username(username) or validate_password(password, confirm)
        if error is None and not add_user(username, password):
            error = "That username is already taken."

        if error:
            return render_template("create_user.html", error=error, username=username), 400

        flash("Account created. You can now log in.", "success")
        return redirect(url_for("login"))

    return render_template("create_user.html")


@app.route("/user", methods=["GET"])
@login_required
def user():
    # User panel where user is redirected after logging in
    return render_template("user.html", username=g.user["username"], user=g.user)


@app.route("/admin", methods=["GET"])
@admin_required
def admin():
    # Admin panel where admins are redirected after login, with the option to
    # reset a user's password (handled by the reset panel)
    users = get_db().execute(
        "SELECT id, username, is_admin, created_at FROM users ORDER BY username"
    ).fetchall()
    return render_template("admin.html", username=g.user["username"], users=users)


@app.route("/login", methods=["POST", "GET"])
def login():
    # Page where users can login; checks if username and password match a user in the database
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = verify_credentials(username, password)
        if user is None:
            return render_template("login.html", error="Invalid username or password.",
                                   username=username), 401
        login_session(user)
        return redirect(url_for("user"))

    return render_template("login.html")


@app.route("/admin_login", methods=["POST", "GET"])
def admin_login():
    # Page where admins can login; checks if username and password match an admin user in the database
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = verify_credentials(username, password)
        if user is None or not user["is_admin"]:
            return render_template("admin_login.html",
                                   error="Invalid admin username or password.",
                                   username=username), 401
        login_session(user, as_admin=True)
        return redirect(url_for("admin"))

    return render_template("admin_login.html")


@app.route("/reset_password", methods=["POST", "GET"])
@admin_required
def reset_password():
    # Page where an admin can reset a user's password
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        confirm = request.form.get("confirm_password", "")

        error = None
        target = get_user_by_username(username) if username else None
        if target is None:
            error = "No user with that username exists."
        else:
            error = validate_password(password, confirm)

        if error:
            return render_template("reset_panel.html", error=error, username=username), 400

        set_password(target["id"], password)
        flash(f"Password for '{target['username']}' has been reset.", "success")
        return redirect(url_for("admin"))

    return render_template("reset_panel.html", username=request.args.get("username", ""))


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("index"))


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
    """Create the database tables (safe to run more than once)."""
    init_db()
    click.echo(f"Database initialised at {app.config['DATABASE']}")


@app.cli.command("create-admin")
@click.argument("username")
@click.password_option()
def create_admin_command(username, password):
    """Create an admin account, or promote an existing user to admin and set their password."""
    error = validate_username(username) or validate_password(password)
    if error:
        raise click.ClickException(error)
    init_db()
    existing = get_user_by_username(username)
    if existing:
        set_password(existing["id"], password)
        get_db().execute("UPDATE users SET is_admin = 1 WHERE id = ?", (existing["id"],))
        get_db().commit()
        click.echo(f"Existing user '{existing['username']}' is now an admin with the new password.")
    else:
        add_user(username, password, is_admin=True)
        click.echo(f"Admin '{username}' created.")


def bootstrap_admin_from_env():
    """Optionally create the first admin from ADMIN_USERNAME / ADMIN_PASSWORD env vars."""
    username = os.environ.get("ADMIN_USERNAME")
    password = os.environ.get("ADMIN_PASSWORD")
    if not username or not password:
        return
    with app.app_context():
        if get_user_by_username(username) is None:
            error = validate_username(username) or validate_password(password)
            if error:
                print(f"[bootstrap] Could not create admin: {error}")
                return
            add_user(username, password, is_admin=True)
            print(f"[bootstrap] Admin '{username}' created.")


def warn_if_no_admin():
    with app.app_context():
        row = get_db().execute("SELECT 1 FROM users WHERE is_admin = 1 LIMIT 1").fetchone()
        if row is None:
            print("[warning] No admin account exists yet. Create one with:\n"
                  "    flask --app app create-admin <username>")


# Make sure the tables exist whenever the app is loaded.
init_db()
bootstrap_admin_from_env()

if __name__ == "__main__":
    warn_if_no_admin()
    app.run(debug=os.environ.get("FLASK_DEBUG", "0") == "1")
