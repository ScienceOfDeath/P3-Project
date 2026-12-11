import hashlib
import os
import re
import secrets
import sqlite3
from datetime import datetime, timedelta, timezone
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

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

app = Flask(__name__, instance_path=os.path.join(BASE_DIR, "instance"))
os.makedirs(app.instance_path, exist_ok=True)

USERNAME_RE = re.compile(r"\A[A-Za-z0-9_.-]{3,32}\Z")
MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 128


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

def _load_secret_key():
    """Use SECRET_KEY from the environment, otherwise a key persisted in the
    instance folder so sessions survive restarts."""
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
    SESSION_COOKIE_SECURE=os.environ.get("SESSION_COOKIE_SECURE", "0") == "1",
    PERMANENT_SESSION_LIFETIME=timedelta(hours=8),
)


# ---------------------------------------------------------------------------
# Database
# ---------------------------------------------------------------------------

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    username      TEXT    NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT    NOT NULL,
    is_admin      INTEGER NOT NULL DEFAULT 0,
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
def close_db(exc):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def init_db():
    db = get_db()
    db.executescript(SCHEMA)
    db.commit()


def get_user_by_username(username):
    return get_db().execute(
        "SELECT * FROM users WHERE username = ?", (username,)
    ).fetchone()


def get_user_by_id(user_id):
    return get_db().execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()


def create_user_record(username, password, is_admin=False):
    db = get_db()
    ts = now_iso()
    db.execute(
        "INSERT INTO users (username, password_hash, is_admin, created_at, updated_at)"
        " VALUES (?, ?, ?, ?, ?)",
        (username, generate_password_hash(password), 1 if is_admin else 0, ts, ts),
    )
    db.commit()


def set_password(user_id, password):
    db = get_db()
    db.execute(
        "UPDATE users SET password_hash = ?, updated_at = ? WHERE id = ?",
        (generate_password_hash(password), now_iso(), user_id),
    )
    db.commit()


# A hash to compare against when the user does not exist, so that login
# timing does not reveal whether a username is registered.
_DUMMY_HASH = generate_password_hash(secrets.token_hex(16))


def authenticate(username, password):
    user = get_user_by_username(username) if username else None
    if user is None:
        check_password_hash(_DUMMY_HASH, password or "")
        return None
    if check_password_hash(user["password_hash"], password or ""):
        return user
    return None


def ensure_admin_exists():
    """Create an initial admin account if none exists.

    Uses ADMIN_USERNAME / ADMIN_PASSWORD from the environment when set;
    otherwise generates a random password and prints it once to the console.
    """
    db = get_db()
    if db.execute("SELECT 1 FROM users WHERE is_admin = 1 LIMIT 1").fetchone():
        return
    username = os.environ.get("ADMIN_USERNAME", "admin")
    password = os.environ.get("ADMIN_PASSWORD")
    if not USERNAME_RE.match(username):
        raise RuntimeError("ADMIN_USERNAME must be 3-32 characters: letters, digits, '_', '.' or '-'.")
    generated = password is None
    if generated:
        password = secrets.token_urlsafe(12)

    existing = get_user_by_username(username)
    if existing:
        db.execute("UPDATE users SET is_admin = 1 WHERE id = ?", (existing["id"],))
        db.commit()
        set_password(existing["id"], password)
    else:
        create_user_record(username, password, is_admin=True)

    if generated:
        print("=" * 60)
        print(" Initial admin account created")
        print(f"   username: {username}")
        print(f"   password: {password}")
        print(" Change it after logging in, or run:")
        print("   flask --app app create-admin")
        print("=" * 60, flush=True)


with app.app_context():
    init_db()
    ensure_admin_exists()


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

def validate_username(username):
    if not USERNAME_RE.match(username or ""):
        return "Username must be 3-32 characters: letters, digits, '_', '.' or '-'."
    return None


def validate_password(password, confirm):
    if not password or len(password) < MIN_PASSWORD_LENGTH:
        return f"Password must be at least {MIN_PASSWORD_LENGTH} characters."
    if len(password) > MAX_PASSWORD_LENGTH:
        return f"Password must be at most {MAX_PASSWORD_LENGTH} characters."
    if password != confirm:
        return "Passwords do not match."
    return None


# ---------------------------------------------------------------------------
# CSRF protection
# ---------------------------------------------------------------------------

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
        token = session.get("_csrf_token")
        sent = request.form.get("csrf_token", "")
        if not token or not secrets.compare_digest(token, sent):
            abort(400, description="Invalid or missing CSRF token. Reload the page and try again.")


# ---------------------------------------------------------------------------
# Authentication helpers
# ---------------------------------------------------------------------------

@app.before_request
def load_current_user():
    g.user = None
    user_id = session.get("user_id")
    if user_id is not None:
        user = get_user_by_id(user_id)
        # Invalidate sessions for deleted users or after a password change.
        if user is None or session.get("pw_stamp") != password_stamp(user):
            session.clear()
        else:
            g.user = user


@app.context_processor
def inject_user():
    return {"current_user": g.get("user")}


def password_stamp(user):
    """Short fingerprint of the password hash; changes whenever the password does."""
    return hashlib.sha256(user["password_hash"].encode()).hexdigest()[:16]


def start_session(user):
    session.clear()  # prevent session fixation
    session.permanent = True
    session["user_id"] = user["id"]
    session["pw_stamp"] = password_stamp(user)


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
        if g.user is None or not g.user["is_admin"]:
            flash("Please log in as an administrator.", "error")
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
    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""
        confirm = request.form.get("confirm_password") or ""

        error = validate_username(username) or validate_password(password, confirm)
        if error is None and get_user_by_username(username):
            error = "That username is already taken."
        if error is None:
            try:
                create_user_record(username, password)
            except sqlite3.IntegrityError:
                error = "That username is already taken."
        if error:
            return render_template("create_user.html", error=error, username=username), 400

        flash("Account created. You can now log in.", "success")
        return redirect(url_for("login"))
    return render_template("create_user.html")


@app.route("/login", methods=["POST", "GET"])
def login():
    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""
        user = authenticate(username, password)
        if user:
            start_session(user)
            return redirect(url_for("user"))
        return render_template(
            "login.html", error="Wrong username or password", username=username
        ), 401
    if g.user:
        return redirect(url_for("user"))
    return render_template("login.html")


@app.route("/admin_login", methods=["POST", "GET"])
def admin_login():
    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""
        user = authenticate(username, password)
        if user and user["is_admin"]:
            start_session(user)
            return redirect(url_for("admin"))
        return render_template(
            "admin_login.html", error="Wrong username or password", username=username
        ), 401
    if g.user and g.user["is_admin"]:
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


@app.route("/user/change_password", methods=["POST"])
@login_required
def change_password():
    current = request.form.get("current_password") or ""
    new = request.form.get("new_password") or ""
    confirm = request.form.get("confirm_password") or ""

    error = None
    if not check_password_hash(g.user["password_hash"], current):
        error = "Current password is incorrect."
    else:
        error = validate_password(new, confirm)
    if error:
        return render_template("user.html", username=g.user["username"], error=error), 400

    set_password(g.user["id"], new)
    start_session(get_user_by_id(g.user["id"]))
    flash("Your password has been changed.", "success")
    return redirect(url_for("user"))


@app.route("/admin", methods=["GET"])
@admin_required
def admin():
    users = get_db().execute(
        "SELECT id, username, is_admin, created_at, updated_at FROM users ORDER BY username"
    ).fetchall()
    return render_template("admin.html", username=g.user["username"], users=users)


@app.route("/admin/reset_password", methods=["POST", "GET"])
@admin_required
def reset_password():
    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""
        confirm = request.form.get("confirm_password") or ""

        target = get_user_by_username(username) if username else None
        error = None
        if target is None:
            error = "No user with that username exists."
        else:
            error = validate_password(password, confirm)
        if error:
            return render_template("admin_reset.html", error=error, username=username), 400

        set_password(target["id"], password)
        if target["id"] == g.user["id"]:
            start_session(get_user_by_id(target["id"]))
        flash(f"Password for '{target['username']}' has been reset.", "success")
        return redirect(url_for("admin"))
    return render_template("admin_reset.html", username=request.args.get("username", ""))


@app.route("/admin/delete_user", methods=["POST"])
@admin_required
def delete_user():
    user_id = request.form.get("user_id", type=int)
    target = get_user_by_id(user_id) if user_id else None
    if target is None:
        flash("User not found.", "error")
    elif target["id"] == g.user["id"]:
        flash("You cannot delete your own account.", "error")
    else:
        db = get_db()
        db.execute("DELETE FROM users WHERE id = ?", (target["id"],))
        db.commit()
        flash(f"User '{target['username']}' deleted.", "success")
    return redirect(url_for("admin"))


# ---------------------------------------------------------------------------
# Error pages
# ---------------------------------------------------------------------------

@app.errorhandler(400)
@app.errorhandler(403)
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
    """Create the database tables (safe to run repeatedly)."""
    init_db()
    click.echo(f"Database ready at {app.config['DATABASE']}")


@app.cli.command("create-admin")
@click.option("--username", prompt=True)
@click.option("--password", prompt=True, hide_input=True, confirmation_prompt=True)
def create_admin_command(username, password):
    """Create an admin account, or promote/reset an existing user to admin."""
    error = validate_username(username) or validate_password(password, password)
    if error:
        raise click.ClickException(error)
    existing = get_user_by_username(username)
    if existing:
        db = get_db()
        db.execute("UPDATE users SET is_admin = 1 WHERE id = ?", (existing["id"],))
        db.commit()
        set_password(existing["id"], password)
        click.echo(f"User '{username}' is now an admin with the new password.")
    else:
        create_user_record(username, password, is_admin=True)
        click.echo(f"Admin '{username}' created.")


if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")
