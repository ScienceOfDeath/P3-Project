"""
Simple Flask web application with user accounts, separate user/admin logins,
and an admin password-reset panel.

Data is stored persistently in a SQLite database file (instance/app.db).
Passwords are stored as salted hashes, never in plain text.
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


def _load_secret_key():
    """Use SECRET_KEY from the environment, or a key persisted in instance/.

    Persisting the key means user sessions survive server restarts.
    """
    env_key = os.environ.get("SECRET_KEY")
    if env_key:
        return env_key
    key_path = os.path.join(app.instance_path, "secret_key")
    if os.path.exists(key_path):
        with open(key_path, "r", encoding="utf-8") as fh:
            return fh.read().strip()
    key = secrets.token_hex(32)
    with open(key_path, "w", encoding="utf-8") as fh:
        fh.write(key)
    return key


app.config.update(
    SECRET_KEY=_load_secret_key(),
    DATABASE=os.environ.get("DATABASE_PATH", os.path.join(app.instance_path, "app.db")),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    # Set SESSION_COOKIE_SECURE=1 when serving over HTTPS.
    SESSION_COOKIE_SECURE=os.environ.get("SESSION_COOKIE_SECURE") == "1",
)

USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,32}$")
MIN_PASSWORD_LEN = 8
MAX_PASSWORD_LEN = 128

# Used to keep login timing constant when a username does not exist,
# so attackers can't discover valid usernames by measuring response time.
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
    """Return a SQLite connection for the current request."""
    if "db" not in g:
        g.db = sqlite3.connect(app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(_exc):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    """Create tables if they don't exist (safe to run repeatedly)."""
    with sqlite3.connect(app.config["DATABASE"]) as conn:
        conn.executescript(SCHEMA)


def get_user_by_username(username):
    return get_db().execute(
        "SELECT * FROM users WHERE username = ?", (username,)
    ).fetchone()


def get_user_by_id(user_id):
    return get_db().execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()


def create_account(username, password, is_admin=False):
    """Insert a new account. Raises sqlite3.IntegrityError if username exists."""
    db = get_db()
    db.execute(
        "INSERT INTO users (username, password_hash, is_admin) VALUES (?, ?, ?)",
        (username, generate_password_hash(password), 1 if is_admin else 0),
    )
    db.commit()


def set_password(user_id, new_password):
    db = get_db()
    db.execute(
        "UPDATE users SET password_hash = ? WHERE id = ?",
        (generate_password_hash(new_password), user_id),
    )
    db.commit()


def admin_exists():
    with sqlite3.connect(app.config["DATABASE"]) as conn:
        return conn.execute("SELECT 1 FROM users WHERE is_admin = 1 LIMIT 1").fetchone() is not None


# ---------------------------------------------------------------------------
# Validation helpers
# ---------------------------------------------------------------------------


def validate_username(username):
    if not USERNAME_RE.match(username):
        return "Username must be 3-32 characters: letters, numbers, '_', '.' or '-'."
    return None


def validate_password(password, confirm):
    if len(password) < MIN_PASSWORD_LEN:
        return f"Password must be at least {MIN_PASSWORD_LEN} characters."
    if len(password) > MAX_PASSWORD_LEN:
        return f"Password must be at most {MAX_PASSWORD_LEN} characters."
    if password != confirm:
        return "Passwords do not match."
    return None


def authenticate(username, password):
    """Return the user row if credentials are valid, otherwise None."""
    user = get_user_by_username(username) if username else None
    if user is None:
        check_password_hash(_DUMMY_HASH, password)  # constant-ish timing
        return None
    if not check_password_hash(user["password_hash"], password):
        return None
    return user


# ---------------------------------------------------------------------------
# CSRF protection & security headers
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
        form_token = request.form.get("csrf_token", "")
        if not token or not secrets.compare_digest(token, form_token):
            abort(400, description="Invalid or missing CSRF token. Please reload the page and try again.")


@app.before_request
def load_current_user():
    """Load the logged-in user from the DB on every request.

    Re-checking the database means a deleted account loses access immediately.
    """
    g.user = None
    user_id = session.get("user_id")
    if user_id is not None:
        g.user = get_user_by_id(user_id)
        if g.user is None:
            session.clear()


@app.after_request
def security_headers(response):
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "same-origin")
    if g.get("user") is not None:
        # Don't let the browser cache authenticated pages.
        response.headers["Cache-Control"] = "no-store"
    return response


# ---------------------------------------------------------------------------
# Access-control decorators
# ---------------------------------------------------------------------------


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
            flash("Admin login required.", "error")
            return redirect(url_for("admin_login"))
        return view(*args, **kwargs)

    return wrapped


def start_session(user):
    # Clear the old session first to prevent session-fixation attacks.
    session.clear()
    session["user_id"] = user["id"]
    session.permanent = False


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/create_user", methods=["GET", "POST"])
def create_user():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        confirm = request.form.get("confirm_password", "")

        error = validate_username(username) or validate_password(password, confirm)
        if error is None:
            try:
                # Public sign-up always creates a regular (non-admin) user.
                create_account(username, password, is_admin=False)
            except sqlite3.IntegrityError:
                error = "That username is already taken."
            else:
                flash("Account created. You can now log in.", "success")
                return redirect(url_for("login"))

        return render_template("create_user.html", error=error, username=username), 400

    return render_template("create_user.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = authenticate(username, password)

        if user is None:
            error = "Wrong username or password."
        elif user["is_admin"]:
            error = "Admin accounts must sign in through the admin login page."
        else:
            start_session(user)
            return redirect(url_for("user"))

        return render_template("login.html", error=error, username=username), 401

    if g.user is not None and not g.user["is_admin"]:
        return redirect(url_for("user"))
    return render_template("login.html")


@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = authenticate(username, password)

        # Same message for "wrong password" and "not an admin" so the admin
        # login page doesn't reveal which accounts exist.
        if user is None or not user["is_admin"]:
            return render_template(
                "admin_login.html", error="Wrong username or password.", username=username
            ), 401

        start_session(user)
        return redirect(url_for("admin"))

    if g.user is not None and g.user["is_admin"]:
        return redirect(url_for("admin"))
    return render_template("admin_login.html")


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("index"))


@app.route("/user")
@login_required
def user():
    if g.user["is_admin"]:
        return redirect(url_for("admin"))
    return render_template("user.html", username=g.user["username"], created_at=g.user["created_at"])


@app.route("/admin")
@admin_required
def admin():
    user_count = get_db().execute(
        "SELECT COUNT(*) FROM users WHERE is_admin = 0"
    ).fetchone()[0]
    return render_template("admin.html", username=g.user["username"], user_count=user_count)


@app.route("/admin/reset_password", methods=["GET", "POST"])
@admin_required
def reset_password():
    db = get_db()
    users = db.execute(
        "SELECT id, username FROM users WHERE is_admin = 0 ORDER BY username COLLATE NOCASE"
    ).fetchall()

    error = None
    selected = ""
    if request.method == "POST":
        selected = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        confirm = request.form.get("confirm_password", "")

        target = get_user_by_username(selected) if selected else None
        if target is None:
            error = "User not found."
        elif target["is_admin"]:
            error = "Admin passwords cannot be reset from this panel."
        else:
            error = validate_password(password, confirm)

        if error is None:
            set_password(target["id"], password)
            flash(f"Password for '{target['username']}' has been reset.", "success")
            return redirect(url_for("reset_password"))

    status = 400 if error else 200
    return render_template("admin_reset.html", users=users, error=error, selected=selected), status


# ---------------------------------------------------------------------------
# Error pages
# ---------------------------------------------------------------------------


@app.errorhandler(400)
@app.errorhandler(404)
@app.errorhandler(405)
@app.errorhandler(500)
def handle_error(err):
    code = getattr(err, "code", 500) or 500
    description = getattr(err, "description", "An unexpected error occurred.")
    return render_template("error.html", code=code, description=description), code


# ---------------------------------------------------------------------------
# CLI commands
# ---------------------------------------------------------------------------


@app.cli.command("init-db")
def init_db_command():
    """Create the database tables."""
    init_db()
    click.echo(f"Database initialised at {app.config['DATABASE']}")


@app.cli.command("create-admin")
@click.option("--username", prompt=True)
@click.password_option()
def create_admin_command(username, password):
    """Create an admin account (admins cannot sign up via the website)."""
    init_db()
    username = username.strip()
    error = validate_username(username) or validate_password(password, password)
    if error:
        raise click.ClickException(error)
    try:
        create_account(username, password, is_admin=True)
    except sqlite3.IntegrityError:
        raise click.ClickException("That username is already taken.")
    click.echo(f"Admin '{username}' created.")


# ---------------------------------------------------------------------------
# Startup
# ---------------------------------------------------------------------------

init_db()

# Optional bootstrap: create the first admin from environment variables.
with app.app_context():
    _admin_user = os.environ.get("ADMIN_USERNAME")
    _admin_pass = os.environ.get("ADMIN_PASSWORD")
    if not admin_exists():
        if _admin_user and _admin_pass:
            _admin_user = _admin_user.strip()
            _err = validate_username(_admin_user) or validate_password(_admin_pass, _admin_pass)
            if _err:
                print(f" * Could not create admin from environment variables: {_err}")
            else:
                try:
                    create_account(_admin_user, _admin_pass, is_admin=True)
                    print(f" * Created admin account '{_admin_user}' from environment variables.")
                except sqlite3.IntegrityError:
                    print(f" * Could not create admin '{_admin_user}': username already taken.")


if __name__ == "__main__":
    if not admin_exists():
        print(" * No admin account exists yet. Create one with:  flask --app app create-admin")
    app.run(
        host=os.environ.get("HOST", "127.0.0.1"),
        port=int(os.environ.get("PORT", "5000")),
        debug=os.environ.get("FLASK_DEBUG") == "1",
    )
