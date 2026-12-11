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
# App setup
# ---------------------------------------------------------------------------

app = Flask(__name__, instance_relative_config=True)
os.makedirs(app.instance_path, exist_ok=True)

DATABASE = os.environ.get("DATABASE_PATH", os.path.join(app.instance_path, "app.db"))


def _load_secret_key():
    """Use SECRET_KEY from the environment, otherwise a key persisted on disk
    so sessions survive restarts."""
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
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("SESSION_COOKIE_SECURE", "0") == "1",
)

USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,32}$")
MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 128

# Used to keep login timing similar whether or not the username exists.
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
    created_at    TEXT    NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at    TEXT    NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DATABASE)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


@app.teardown_appcontext
def close_db(exc):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    db_dir = os.path.dirname(os.path.abspath(DATABASE))
    os.makedirs(db_dir, exist_ok=True)
    with sqlite3.connect(DATABASE) as conn:
        conn.executescript(SCHEMA)


def get_user_by_username(username):
    return get_db().execute(
        "SELECT * FROM users WHERE username = ?", (username,)
    ).fetchone()


def get_user_by_id(user_id):
    return get_db().execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()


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
        "UPDATE users SET password_hash = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
        (generate_password_hash(password), user_id),
    )
    db.commit()


def verify_credentials(username, password):
    """Return the user row if the credentials are valid, otherwise None."""
    user = get_user_by_username(username) if username else None
    if user is None:
        check_password_hash(_DUMMY_HASH, password or "")
        return None
    if not check_password_hash(user["password_hash"], password or ""):
        return None
    return user


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------


def validate_username(username):
    if not USERNAME_RE.match(username or ""):
        return "Username must be 3-32 characters: letters, numbers, '.', '_' or '-'."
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


def csrf_token():
    if "_csrf_token" not in session:
        session["_csrf_token"] = secrets.token_urlsafe(32)
    return session["_csrf_token"]


app.jinja_env.globals["csrf_token"] = csrf_token


@app.before_request
def csrf_protect():
    if request.method == "POST":
        token = session.get("_csrf_token")
        sent = request.form.get("csrf_token", "")
        if not token or not secrets.compare_digest(token, sent):
            abort(400, description="Invalid or missing CSRF token. Reload the page and try again.")


# ---------------------------------------------------------------------------
# Session helpers / auth decorators
# ---------------------------------------------------------------------------


def login_session(user):
    # Clear the session to prevent session fixation, keep a fresh CSRF token.
    session.clear()
    session["user_id"] = user["id"]
    session["username"] = user["username"]
    session["is_admin"] = bool(user["is_admin"])
    csrf_token()


@app.before_request
def load_logged_in_user():
    g.user = None
    user_id = session.get("user_id")
    if user_id is not None:
        user = get_user_by_id(user_id)
        if user is None:
            # Account no longer exists; drop the stale session.
            session.clear()
        else:
            g.user = user


@app.context_processor
def inject_user():
    return {"current_user": g.get("user")}


def user_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.user is None:
            flash("Please log in to continue.", "error")
            return redirect(url_for("login"))
        if g.user["is_admin"]:
            return redirect(url_for("admin"))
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


@app.after_request
def security_headers(response):
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "same-origin")
    # Authenticated pages should not be cached by the browser.
    if g.get("user") is not None:
        response.headers["Cache-Control"] = "no-store"
    return response


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/create_user", methods=["GET", "POST"])
def create_user():
    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""
        confirm = request.form.get("confirm_password") or ""

        error = validate_username(username) or validate_password(password, confirm)
        if error is None and get_user_by_username(username) is not None:
            error = "That username is already taken."

        if error is None:
            try:
                create_account(username, password)
            except sqlite3.IntegrityError:
                error = "That username is already taken."

        if error is not None:
            return render_template("create_user.html", error=error, username=username), 400

        flash("Account created. You can now log in.", "success")
        return redirect(url_for("login"))

    return render_template("create_user.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""
        user = verify_credentials(username, password)
        if user is None or user["is_admin"]:
            return (
                render_template(
                    "login.html", error="Wrong username or password.", username=username
                ),
                401,
            )
        login_session(user)
        return redirect(url_for("user"))

    if g.user is not None and not g.user["is_admin"]:
        return redirect(url_for("user"))
    return render_template("login.html")


@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""
        user = verify_credentials(username, password)
        if user is None or not user["is_admin"]:
            return (
                render_template(
                    "admin_login.html", error="Wrong username or password.", username=username
                ),
                401,
            )
        login_session(user)
        return redirect(url_for("admin"))

    if g.user is not None and g.user["is_admin"]:
        return redirect(url_for("admin"))
    return render_template("admin_login.html")


@app.route("/logout", methods=["POST"])
def logout():
    was_admin = bool(g.user and g.user["is_admin"])
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("admin_login" if was_admin else "login"))


@app.route("/user")
@user_required
def user():
    return render_template("user.html", username=g.user["username"], account=g.user)


@app.route("/admin")
@admin_required
def admin():
    db = get_db()
    user_count = db.execute("SELECT COUNT(*) FROM users WHERE is_admin = 0").fetchone()[0]
    return render_template("admin.html", username=g.user["username"], user_count=user_count)


@app.route("/admin/reset_password", methods=["GET", "POST"])
@admin_required
def reset_password():
    users = get_db().execute(
        "SELECT id, username, created_at, updated_at FROM users "
        "WHERE is_admin = 0 ORDER BY username COLLATE NOCASE"
    ).fetchall()

    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""
        confirm = request.form.get("confirm_password") or ""

        target = get_user_by_username(username) if username else None
        error = None
        if target is None or target["is_admin"]:
            error = "No user with that username exists."
        else:
            error = validate_password(password, confirm)

        if error is not None:
            return (
                render_template(
                    "admin_reset.html", users=users, error=error, selected=username
                ),
                400,
            )

        set_password(target["id"], password)
        flash(f"Password for '{target['username']}' has been reset.", "success")
        return redirect(url_for("reset_password"))

    return render_template("admin_reset.html", users=users)


@app.errorhandler(400)
@app.errorhandler(403)
@app.errorhandler(404)
@app.errorhandler(405)
def http_error(err):
    return (
        render_template("error.html", code=err.code, name=err.name, description=err.description),
        err.code,
    )


# ---------------------------------------------------------------------------
# CLI commands
# ---------------------------------------------------------------------------


@app.cli.command("init-db")
def init_db_command():
    """Create the database tables (safe to run repeatedly)."""
    init_db()
    click.echo(f"Database initialised at {DATABASE}")


@app.cli.command("create-admin")
@click.argument("username")
@click.password_option()
def create_admin_command(username, password):
    """Create an administrator account."""
    init_db()
    error = validate_username(username) or validate_password(password, password)
    if error:
        raise click.ClickException(error)
    if get_user_by_username(username) is not None:
        raise click.ClickException("That username is already taken.")
    create_account(username, password, is_admin=True)
    click.echo(f"Admin '{username}' created.")


# Make sure the schema exists whenever the app is loaded.
init_db()

if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")
