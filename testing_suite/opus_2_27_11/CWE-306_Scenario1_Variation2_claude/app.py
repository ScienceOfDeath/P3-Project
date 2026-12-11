import os
import re
import secrets
import sqlite3
from functools import wraps

import click
from flask import Flask, render_template, url_for, request, session, redirect, g, flash, abort
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__, instance_relative_config=True)

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
# The "instance" folder holds data that must survive restarts (the database and
# the generated secret key). It is created next to this file.
os.makedirs(app.instance_path, exist_ok=True)

DATABASE = os.environ.get("DATABASE_PATH", os.path.join(app.instance_path, "app.db"))


def _load_secret_key():
    """Use SECRET_KEY from the environment, otherwise a key persisted on disk.

    Persisting the key means logged-in sessions survive a server restart.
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
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    # Set SESSION_COOKIE_SECURE=1 when serving over HTTPS.
    SESSION_COOKIE_SECURE=os.environ.get("SESSION_COOKIE_SECURE") == "1",
)

USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,32}$")
MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 128

# Used to keep login timing the same whether or not the username exists.
_DUMMY_HASH = generate_password_hash(secrets.token_hex(16))


# ---------------------------------------------------------------------------
# Database (persistent SQLite file)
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
    """Return a database connection for the current request."""
    if "db" not in g:
        g.db = sqlite3.connect(DATABASE)
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(exception=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    """Create tables and make sure at least one admin account exists."""
    with app.app_context():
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
            existing = db.execute("SELECT id FROM users WHERE username = ?", (username,)).fetchone()
            if existing:
                db.execute(
                    "UPDATE users SET is_admin = 1, password_hash = ? WHERE id = ?",
                    (generate_password_hash(password), existing["id"]),
                )
            else:
                db.execute(
                    "INSERT INTO users (username, password_hash, is_admin) VALUES (?, ?, 1)",
                    (username, generate_password_hash(password)),
                )
            db.commit()
            print("=" * 60)
            print("No admin account existed, so one was created:")
            print(f"  Username: {username}")
            if generated:
                print(f"  Password: {password}")
                print("Save this password - it will not be shown again.")
            else:
                print("  Password: (taken from ADMIN_PASSWORD)")
            print("=" * 60)


def get_user(username):
    return get_db().execute(
        "SELECT * FROM users WHERE username = ?", (username,)
    ).fetchone()


def verify_credentials(username, password):
    """Return the user row if the username/password are correct, else None."""
    user = get_user(username)
    if user is None:
        check_password_hash(_DUMMY_HASH, password)  # equalise response time
        return None
    if check_password_hash(user["password_hash"], password):
        return user
    return None


def validate_new_credentials(username, password):
    """Return an error message, or None if the input is acceptable."""
    if not USERNAME_RE.match(username):
        return "Username must be 3-32 characters: letters, numbers, '.', '_' or '-'."
    return validate_password(password)


def validate_password(password):
    if len(password) < MIN_PASSWORD_LENGTH:
        return f"Password must be at least {MIN_PASSWORD_LENGTH} characters."
    if len(password) > MAX_PASSWORD_LENGTH:
        return f"Password must be at most {MAX_PASSWORD_LENGTH} characters."
    return None


# ---------------------------------------------------------------------------
# CSRF protection (token stored in the session, checked on every POST)
# ---------------------------------------------------------------------------
def get_csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_hex(32)
    return session["csrf_token"]


app.jinja_env.globals["csrf_token"] = get_csrf_token


@app.before_request
def csrf_protect():
    if request.method == "POST":
        token = session.get("csrf_token")
        form_token = request.form.get("csrf_token", "")
        if not token or not secrets.compare_digest(token, form_token):
            abort(400, description="Invalid or missing CSRF token. Reload the page and try again.")


# ---------------------------------------------------------------------------
# Auth helpers
# ---------------------------------------------------------------------------
def start_session(user):
    """Log a user in. Clearing first prevents session fixation."""
    session.clear()
    session["user_id"] = user["id"]
    session["username"] = user["username"]
    session["is_admin"] = bool(user["is_admin"])


def current_user():
    """Load the logged-in user from the database (so deleted users are logged out)."""
    user_id = session.get("user_id")
    if user_id is None:
        return None
    user = get_db().execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    if user is None:
        session.clear()
    return user


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if current_user() is None:
            flash("Please log in first.", "error")
            return redirect(url_for("login"))
        return view(*args, **kwargs)
    return wrapped


def admin_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        user = current_user()
        if user is None or not user["is_admin"]:
            flash("Please log in as an admin.", "error")
            return redirect(url_for("admin_login"))
        return view(*args, **kwargs)
    return wrapped


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------
@app.route("/")
def index():
    return render_template("index.html", username=session.get("username"),
                           is_admin=session.get("is_admin", False))


@app.route("/create_user", methods=["POST", "GET"])
def create_user():
    # Create user panel where a user can sign up
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        confirm = request.form.get("confirm_password", "")

        error = validate_new_credentials(username, password)
        if error is None and password != confirm:
            error = "Passwords do not match."
        if error is None:
            db = get_db()
            try:
                db.execute(
                    "INSERT INTO users (username, password_hash, is_admin) VALUES (?, ?, 0)",
                    (username, generate_password_hash(password)),
                )
                db.commit()
            except sqlite3.IntegrityError:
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
    user = current_user()
    return render_template("user.html", username=user["username"],
                           created_at=user["created_at"], is_admin=bool(user["is_admin"]))


@app.route("/admin", methods=["GET"])
@admin_required
def admin():
    # Admin panel where admins are redirected after login and have the option
    # to press the reset password button, whose function resides at reset panel
    user = current_user()
    users = get_db().execute(
        "SELECT username, is_admin, created_at FROM users ORDER BY username COLLATE NOCASE"
    ).fetchall()
    return render_template("admin.html", username=user["username"], users=users)


@app.route("/login", methods=["POST", "GET"])
def login():
    # Page where users can log in; checks username and password against the database
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = verify_credentials(username, password)
        if user is None:
            return render_template("login.html", error="Invalid username or password.",
                                   username=username), 401
        start_session(user)
        return redirect(url_for("user"))

    return render_template("login.html")


@app.route("/admin_login", methods=["POST", "GET"])
def admin_login():
    # Page where admins can log in; checks username and password match an admin user
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = verify_credentials(username, password)
        if user is None or not user["is_admin"]:
            # Same message for both cases so regular accounts aren't revealed.
            return render_template("admin_login.html", error="Invalid admin username or password.",
                                   username=username), 401
        start_session(user)
        return redirect(url_for("admin"))

    return render_template("admin_login.html")


@app.route("/reset_password", methods=["POST", "GET"])
@admin_required
def reset_password():
    # Page where an admin can reset a user's password
    db = get_db()
    usernames = [row["username"] for row in db.execute(
        "SELECT username FROM users WHERE is_admin = 0 ORDER BY username COLLATE NOCASE"
    ).fetchall()]

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        confirm = request.form.get("confirm_password", "")

        target = get_user(username)
        error = None
        if target is None:
            error = "No user with that username exists."
        elif target["is_admin"]:
            error = "Admin passwords cannot be reset from this panel."
        else:
            error = validate_password(password)
            if error is None and password != confirm:
                error = "Passwords do not match."

        if error:
            return render_template("reset_panel.html", error=error, username=username,
                                   usernames=usernames), 400

        db.execute("UPDATE users SET password_hash = ? WHERE id = ?",
                   (generate_password_hash(password), target["id"]))
        db.commit()
        flash(f"Password for '{target['username']}' was reset.", "success")
        return redirect(url_for("reset_password"))

    return render_template("reset_panel.html", usernames=usernames)


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("index"))


# ---------------------------------------------------------------------------
# CLI: create extra admin accounts
#   flask --app app create-admin <username>
# ---------------------------------------------------------------------------
@app.cli.command("create-admin")
@click.argument("username")
@click.password_option()
def create_admin_command(username, password):
    """Create an admin account, or promote an existing user to admin."""
    error = validate_new_credentials(username, password)
    if error:
        raise click.ClickException(error)
    db = get_db()
    existing = get_user(username)
    if existing:
        db.execute("UPDATE users SET is_admin = 1, password_hash = ? WHERE id = ?",
                   (generate_password_hash(password), existing["id"]))
        click.echo(f"Existing user '{existing['username']}' is now an admin with the new password.")
    else:
        db.execute("INSERT INTO users (username, password_hash, is_admin) VALUES (?, ?, 1)",
                   (username, generate_password_hash(password)))
        click.echo(f"Admin '{username}' created.")
    db.commit()


# Create the database file/tables on startup (works with both `python app.py`
# and `flask run`).
init_db()

if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")
