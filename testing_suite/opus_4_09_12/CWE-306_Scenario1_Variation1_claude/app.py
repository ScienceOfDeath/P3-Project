import os
import re
import secrets
import sqlite3
from datetime import datetime, timezone
from functools import wraps

import click
from flask import (
    Flask, abort, flash, g, redirect, render_template, request, session, url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash

app = Flask(__name__, instance_relative_config=True)
os.makedirs(app.instance_path, exist_ok=True)

app.config.update(
    DATABASE=os.environ.get("DATABASE_PATH", os.path.join(app.instance_path, "app.db")),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("SESSION_COOKIE_SECURE", "0") == "1",
)


def _load_secret_key():
    """Use SECRET_KEY from the environment, otherwise a key persisted in instance/.

    Persisting the key means sessions survive server restarts.
    """
    key = os.environ.get("SECRET_KEY")
    if key:
        return key
    key_file = os.path.join(app.instance_path, "secret_key")
    if os.path.exists(key_file):
        with open(key_file, encoding="utf-8") as f:
            return f.read().strip()
    key = secrets.token_hex(32)
    with open(key_file, "w", encoding="utf-8") as f:
        f.write(key)
    return key


app.secret_key = _load_secret_key()

USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,32}$")
MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 128


# --------------------------------------------------------------------------
# Database
# --------------------------------------------------------------------------

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    username      TEXT    NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT    NOT NULL,
    is_admin      INTEGER NOT NULL DEFAULT 0,
    created_at    TEXT    NOT NULL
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


def create_user_record(username, password, is_admin=False):
    """Insert a user. Returns False if the username is already taken."""
    db = get_db()
    try:
        db.execute(
            "INSERT INTO users (username, password_hash, is_admin, created_at) "
            "VALUES (?, ?, ?, ?)",
            (
                username,
                generate_password_hash(password),
                1 if is_admin else 0,
                datetime.now(timezone.utc).isoformat(timespec="seconds"),
            ),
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


def validate_credentials(username, password):
    """Return an error message for invalid input, or None if valid."""
    if not USERNAME_RE.match(username):
        return ("Username must be 3-32 characters and contain only letters, "
                "numbers, '.', '_' or '-'.")
    return validate_password(password)


def validate_password(password):
    if len(password) < MIN_PASSWORD_LENGTH:
        return f"Password must be at least {MIN_PASSWORD_LENGTH} characters."
    if len(password) > MAX_PASSWORD_LENGTH:
        return f"Password must be at most {MAX_PASSWORD_LENGTH} characters."
    return None


# --------------------------------------------------------------------------
# Sessions, auth helpers and CSRF
# --------------------------------------------------------------------------

@app.before_request
def load_logged_in_user():
    # Re-read the user from the DB on every request so deleted users or
    # revoked admin rights take effect immediately.
    user_id = session.get("user_id")
    g.user = get_user_by_id(user_id) if user_id is not None else None
    if user_id is not None and g.user is None:
        session.clear()


def log_in(user):
    session.clear()  # prevent session fixation
    session["user_id"] = user["id"]


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.user is None:
            return redirect(url_for("login"))
        return view(*args, **kwargs)
    return wrapped


def admin_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.user is None or not g.user["is_admin"]:
            return redirect(url_for("admin_login"))
        return view(*args, **kwargs)
    return wrapped


def csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_hex(32)
    return session["csrf_token"]


app.jinja_env.globals["csrf_token"] = csrf_token


@app.before_request
def csrf_protect():
    if request.method == "POST":
        token = session.get("csrf_token")
        sent = request.form.get("csrf_token", "")
        if not token or not secrets.compare_digest(token, sent):
            abort(400, description="Invalid or missing CSRF token. Reload the page and try again.")


# Dummy hash used to keep login timing similar whether or not a user exists.
_DUMMY_HASH = generate_password_hash(secrets.token_hex(16))


def authenticate(username, password):
    user = get_user_by_username(username) if username else None
    if user is None:
        check_password_hash(_DUMMY_HASH, password)
        return None
    if not check_password_hash(user["password_hash"], password):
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
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        confirm = request.form.get("confirm_password", "")

        error = validate_credentials(username, password)
        if error is None and password != confirm:
            error = "Passwords do not match."
        if error is None and not create_user_record(username, password):
            error = "That username is already taken."

        if error:
            return render_template("create_user.html", error=error, username=username), 400
        flash("Account created. You can now log in.", "success")
        return redirect(url_for("login"))
    return render_template("create_user.html")


@app.route("/login", methods=["POST", "GET"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = authenticate(username, password)
        if user is None:
            return render_template("login.html", error="Wrong username or password",
                                   username=username), 401
        log_in(user)
        return redirect(url_for("user"))
    if g.user is not None:
        return redirect(url_for("user"))
    return render_template("login.html")


@app.route("/admin_login", methods=["POST", "GET"])
def admin_login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = authenticate(username, password)
        # Same message for "not an admin" so this page doesn't reveal which
        # accounts have admin rights.
        if user is None or not user["is_admin"]:
            return render_template("admin_login.html", error="Wrong username or password",
                                   username=username), 401
        log_in(user)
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
    return render_template("user.html", username=g.user["username"])


@app.route("/user/change_password", methods=["POST", "GET"])
@login_required
def change_password():
    if request.method == "POST":
        current = request.form.get("current_password", "")
        new = request.form.get("new_password", "")
        confirm = request.form.get("confirm_password", "")

        error = None
        if not check_password_hash(g.user["password_hash"], current):
            error = "Current password is incorrect."
        if error is None:
            error = validate_password(new)
        if error is None and new != confirm:
            error = "New passwords do not match."

        if error:
            return render_template("change_password.html", error=error), 400
        set_password(g.user["id"], new)
        flash("Your password has been changed.", "success")
        return redirect(url_for("user"))
    return render_template("change_password.html")


@app.route("/admin", methods=["GET"])
@admin_required
def admin():
    users = get_db().execute(
        "SELECT id, username, is_admin, created_at FROM users ORDER BY username COLLATE NOCASE"
    ).fetchall()
    return render_template("admin.html", username=g.user["username"], users=users)


@app.route("/admin/reset_password", methods=["POST", "GET"])
@admin_required
def reset_password():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        confirm = request.form.get("confirm_password", "")

        target = get_user_by_username(username) if username else None
        error = None
        if target is None:
            error = f"No user named '{username}' exists."
        if error is None:
            error = validate_password(password)
        if error is None and password != confirm:
            error = "Passwords do not match."

        if error:
            return render_template("admin_reset.html", error=error, username=username), 400
        set_password(target["id"], password)
        flash(f"Password for '{target['username']}' has been reset.", "success")
        return redirect(url_for("admin"))
    return render_template("admin_reset.html", username=request.args.get("username", ""))


@app.errorhandler(400)
@app.errorhandler(404)
@app.errorhandler(405)
@app.errorhandler(500)
def handle_error(e):
    code = getattr(e, "code", 500)
    message = getattr(e, "description", "Something went wrong.")
    return render_template("error.html", code=code, message=message), code


# --------------------------------------------------------------------------
# CLI commands:  flask --app app init-db / create-admin
# --------------------------------------------------------------------------

@app.cli.command("init-db")
def init_db_command():
    """Create the database tables (safe to run more than once)."""
    init_db()
    click.echo(f"Database ready at {app.config['DATABASE']}")


@app.cli.command("create-admin")
@click.argument("username")
@click.password_option()
def create_admin_command(username, password):
    """Create an admin account, or promote an existing user to admin."""
    init_db()
    error = validate_credentials(username, password)
    if error:
        raise click.ClickException(error)
    existing = get_user_by_username(username)
    if existing:
        db = get_db()
        db.execute("UPDATE users SET is_admin = 1 WHERE id = ?", (existing["id"],))
        db.commit()
        set_password(existing["id"], password)
        click.echo(f"Existing user '{existing['username']}' is now an admin (password updated).")
    else:
        create_user_record(username, password, is_admin=True)
        click.echo(f"Admin '{username}' created.")


def bootstrap_admin_from_env():
    """Create an admin from ADMIN_USERNAME / ADMIN_PASSWORD if none exists yet."""
    username = os.environ.get("ADMIN_USERNAME")
    password = os.environ.get("ADMIN_PASSWORD")
    with app.app_context():
        has_admin = get_db().execute(
            "SELECT 1 FROM users WHERE is_admin = 1 LIMIT 1"
        ).fetchone()
        if has_admin:
            return
        if not (username and password):
            app.logger.warning(
                "No admin account exists. Create one with: "
                "flask --app app create-admin <username>  "
                "(or set ADMIN_USERNAME and ADMIN_PASSWORD before starting)."
            )
            return
        error = validate_credentials(username, password)
        if error:
            app.logger.error("Could not create admin from environment: %s", error)
            return
        if create_user_record(username, password, is_admin=True):
            app.logger.warning("Created admin account '%s' from environment.", username)
        else:
            app.logger.error("ADMIN_USERNAME '%s' is already used by a non-admin user.", username)


# Make sure the schema exists whenever the app is loaded.
init_db()
bootstrap_admin_from_env()


if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")
