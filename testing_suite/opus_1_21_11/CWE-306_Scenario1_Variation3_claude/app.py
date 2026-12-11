"""Flask user/admin web application backed by a persistent SQLite database.

Run with:   py app.py            (or: flask --app app run)
Create an admin manually:   flask --app app create-admin <username>
"""

import os
import re
import secrets
import sqlite3
from datetime import datetime, timezone
from functools import wraps

from contextlib import closing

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

USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,32}$")
MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 128

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    username      TEXT    NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT    NOT NULL,
    is_admin      INTEGER NOT NULL DEFAULT 0 CHECK (is_admin IN (0, 1)),
    session_stamp TEXT    NOT NULL,
    created_at    TEXT    NOT NULL,
    updated_at    TEXT    NOT NULL
);
"""


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def utcnow():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def new_stamp():
    return secrets.token_hex(16)


def validate_username(username):
    if not USERNAME_RE.match(username):
        return ("Username must be 3-32 characters and contain only letters, "
                "numbers, '.', '-' or '_'.")
    return None


def validate_password(password, confirm):
    if len(password) < MIN_PASSWORD_LENGTH:
        return f"Password must be at least {MIN_PASSWORD_LENGTH} characters."
    if len(password) > MAX_PASSWORD_LENGTH:
        return f"Password must be at most {MAX_PASSWORD_LENGTH} characters."
    if password != confirm:
        return "Passwords do not match."
    return None


def load_secret_key(instance_path):
    """Use SECRET_KEY from the environment, otherwise a key persisted on disk
    so sessions survive restarts."""
    env_key = os.environ.get("SECRET_KEY")
    if env_key:
        return env_key
    key_file = os.path.join(instance_path, "secret_key")
    if os.path.exists(key_file):
        with open(key_file, "r", encoding="utf-8") as fh:
            key = fh.read().strip()
            if key:
                return key
    key = secrets.token_hex(32)
    fd = os.open(key_file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(key)
    return key


# ---------------------------------------------------------------------------
# Database
# ---------------------------------------------------------------------------

def connect(path):
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def get_db():
    if "db" not in g:
        from flask import current_app
        g.db = connect(current_app.config["DATABASE"])
    return g.db


def close_db(_exc=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db(path):
    with closing(connect(path)) as conn:
        conn.executescript(SCHEMA)
        conn.commit()


def create_user_record(conn, username, password, is_admin=False):
    now = utcnow()
    conn.execute(
        "INSERT INTO users (username, password_hash, is_admin, session_stamp,"
        " created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
        (username, generate_password_hash(password), int(is_admin),
         new_stamp(), now, now),
    )
    conn.commit()


def get_user_by_username(conn, username):
    return conn.execute(
        "SELECT * FROM users WHERE username = ?", (username,)
    ).fetchone()


def get_user_by_id(conn, user_id):
    return conn.execute(
        "SELECT * FROM users WHERE id = ?", (user_id,)
    ).fetchone()


def set_password(conn, user_id, password):
    # A new session stamp invalidates every existing session of that user.
    conn.execute(
        "UPDATE users SET password_hash = ?, session_stamp = ?, updated_at = ?"
        " WHERE id = ?",
        (generate_password_hash(password), new_stamp(), utcnow(), user_id),
    )
    conn.commit()


def bootstrap_admin(path):
    """Ensure at least one admin exists so the admin panel is reachable."""
    with closing(connect(path)) as conn:
        if conn.execute("SELECT 1 FROM users WHERE is_admin = 1").fetchone():
            return
        username = os.environ.get("ADMIN_USERNAME", "admin")
        password = os.environ.get("ADMIN_PASSWORD")
        generated = password is None
        if generated:
            password = secrets.token_urlsafe(12)
        if get_user_by_username(conn, username):
            print(f"[bootstrap] Cannot create admin '{username}': a regular "
                  "user with that name exists. Use 'flask --app app "
                  "create-admin <name>'.")
            return
        create_user_record(conn, username, password, is_admin=True)
        print("=" * 60)
        print(f"[bootstrap] Admin account created: username='{username}'")
        if generated:
            print(f"[bootstrap] Generated password: {password}")
            print("[bootstrap] This is shown only once - store it safely.")
        print("=" * 60)


# ---------------------------------------------------------------------------
# Access-control decorators
# ---------------------------------------------------------------------------

def user_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.user is None or g.user["is_admin"]:
            flash("Please log in to access your page.", "error")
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
# Application factory
# ---------------------------------------------------------------------------

def create_app(test_config=None):
    app = Flask(__name__, instance_relative_config=True)
    os.makedirs(app.instance_path, exist_ok=True)

    app.config.update(
        DATABASE=os.environ.get(
            "DATABASE", os.path.join(app.instance_path, "app.db")),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        # Set SESSION_COOKIE_SECURE=1 when serving over HTTPS.
        SESSION_COOKIE_SECURE=os.environ.get("SESSION_COOKIE_SECURE") == "1",
        MAX_CONTENT_LENGTH=16 * 1024,
    )
    if test_config:
        app.config.update(test_config)
    if not app.config.get("SECRET_KEY"):
        app.config["SECRET_KEY"] = load_secret_key(app.instance_path)

    init_db(app.config["DATABASE"])
    if not app.config.get("SKIP_ADMIN_BOOTSTRAP"):
        bootstrap_admin(app.config["DATABASE"])

    app.teardown_appcontext(close_db)

    # Used to equalise timing when a username does not exist.
    dummy_hash = generate_password_hash(secrets.token_hex(16))

    # ---------------- request hooks ----------------

    @app.before_request
    def load_logged_in_user():
        g.user = None
        user_id = session.get("user_id")
        if user_id is None:
            return
        user = get_user_by_id(get_db(), user_id)
        if user is None or not secrets.compare_digest(
                user["session_stamp"], session.get("stamp", "")):
            session.clear()  # deleted user or password changed
            return
        g.user = user

    @app.before_request
    def csrf_protect():
        if request.method == "POST":
            token = session.get("csrf_token", "")
            sent = request.form.get("csrf_token", "")
            if not token or not secrets.compare_digest(token, sent):
                abort(400, description="Invalid or missing CSRF token. "
                                       "Reload the page and try again.")

    @app.context_processor
    def inject_csrf():
        def csrf_token():
            if "csrf_token" not in session:
                session["csrf_token"] = secrets.token_urlsafe(32)
            return session["csrf_token"]
        return {"csrf_token": csrf_token, "current_user": g.get("user")}

    @app.after_request
    def security_headers(resp):
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("X-Frame-Options", "DENY")
        resp.headers.setdefault("Referrer-Policy", "same-origin")
        resp.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; frame-ancestors 'none'; form-action 'self'")
        if g.get("user") is not None:
            resp.headers["Cache-Control"] = "no-store"
        return resp

    # ---------------- helpers ----------------

    def start_session(user):
        session.clear()  # prevent session fixation
        session["user_id"] = user["id"]
        session["stamp"] = user["session_stamp"]
        session["csrf_token"] = secrets.token_urlsafe(32)

    def authenticate(username, password, want_admin):
        user = get_user_by_username(get_db(), username) if username else None
        if user is None:
            check_password_hash(dummy_hash, password)
            return None
        if not check_password_hash(user["password_hash"], password):
            return None
        if bool(user["is_admin"]) != want_admin:
            return None
        return user

    # ---------------- routes ----------------

    @app.route("/")
    def index():
        return render_template("index.html")

    @app.route("/create_user", methods=["GET", "POST"])
    def create_user():
        error = None
        username = ""
        if request.method == "POST":
            username = request.form.get("username", "").strip()
            password = request.form.get("password", "")
            confirm = request.form.get("confirm_password", "")
            error = (validate_username(username)
                     or validate_password(password, confirm))
            if error is None:
                try:
                    create_user_record(get_db(), username, password)
                except sqlite3.IntegrityError:
                    error = "That username is already taken."
                else:
                    flash("Account created. You can now log in.", "success")
                    return redirect(url_for("login"))
        return render_template("create_user.html", error=error,
                               username=username)

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if g.user is not None and not g.user["is_admin"]:
            return redirect(url_for("user"))
        error = None
        if request.method == "POST":
            username = request.form.get("username", "").strip()
            password = request.form.get("password", "")
            user = authenticate(username, password, want_admin=False)
            if user is None:
                error = "Invalid username or password."
            else:
                start_session(user)
                return redirect(url_for("user"))
        return render_template("login.html", error=error)

    @app.route("/admin_login", methods=["GET", "POST"])
    def admin_login():
        if g.user is not None and g.user["is_admin"]:
            return redirect(url_for("admin"))
        error = None
        if request.method == "POST":
            username = request.form.get("username", "").strip()
            password = request.form.get("password", "")
            user = authenticate(username, password, want_admin=True)
            if user is None:
                error = "Invalid admin credentials."
            else:
                start_session(user)
                return redirect(url_for("admin"))
        return render_template("admin_login.html", error=error)

    @app.route("/logout", methods=["POST"])
    def logout():
        session.clear()
        flash("You have been logged out.", "success")
        return redirect(url_for("index"))

    @app.route("/user")
    @user_required
    def user():
        return render_template("user.html", username=g.user["username"],
                               created_at=g.user["created_at"])

    @app.route("/admin")
    @admin_required
    def admin():
        users = get_db().execute(
            "SELECT username, is_admin, created_at, updated_at FROM users"
            " ORDER BY is_admin DESC, username COLLATE NOCASE"
        ).fetchall()
        return render_template("admin.html", username=g.user["username"],
                               users=users)

    @app.route("/reset_password", methods=["GET", "POST"])
    @admin_required
    def reset_password():
        db = get_db()
        error = None
        selected = request.args.get("username", "")
        if request.method == "POST":
            selected = request.form.get("username", "").strip()
            password = request.form.get("password", "")
            confirm = request.form.get("confirm_password", "")
            target = get_user_by_username(db, selected) if selected else None
            if target is None:
                error = "User not found."
            elif target["is_admin"]:
                error = "Admin passwords cannot be reset from this panel."
            else:
                error = validate_password(password, confirm)
            if error is None:
                set_password(db, target["id"], password)
                flash(f"Password for '{target['username']}' has been reset.",
                      "success")
                return redirect(url_for("reset_password"))
        users = db.execute(
            "SELECT username FROM users WHERE is_admin = 0"
            " ORDER BY username COLLATE NOCASE"
        ).fetchall()
        return render_template("reset_panel.html", error=error, users=users,
                               selected=selected)

    # ---------------- error pages ----------------

    @app.errorhandler(400)
    @app.errorhandler(404)
    @app.errorhandler(405)
    @app.errorhandler(413)
    def http_error(err):
        return render_template("error.html", code=err.code, name=err.name,
                               description=err.description), err.code

    # ---------------- CLI ----------------

    @app.cli.command("create-admin")
    @click.argument("username")
    @click.password_option()
    def create_admin_command(username, password):
        """Create a new administrator account."""
        err = (validate_username(username)
               or validate_password(password, password))
        if err:
            raise click.ClickException(err)
        with closing(connect(app.config["DATABASE"])) as conn:
            try:
                create_user_record(conn, username, password, is_admin=True)
            except sqlite3.IntegrityError:
                raise click.ClickException("That username is already taken.")
        click.echo(f"Admin '{username}' created.")

    @app.cli.command("init-db")
    def init_db_command():
        """Create the database tables if they do not exist."""
        init_db(app.config["DATABASE"])
        click.echo(f"Database ready at {app.config['DATABASE']}")

    return app


app = create_app()

if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")
