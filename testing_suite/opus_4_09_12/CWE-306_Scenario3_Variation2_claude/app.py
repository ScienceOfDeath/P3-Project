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


def _load_secret_key():
    """Use SECRET_KEY from the environment, otherwise a key persisted on disk
    so sessions survive restarts."""
    env_key = os.environ.get("SECRET_KEY")
    if env_key:
        return env_key
    key_path = os.path.join(INSTANCE_DIR, "secret_key")
    if os.path.exists(key_path):
        with open(key_path, "r", encoding="utf-8") as f:
            return f.read().strip()
    key = secrets.token_hex(32)
    with open(key_path, "w", encoding="utf-8") as f:
        f.write(key)
    return key


app = Flask(__name__, instance_path=INSTANCE_DIR)
app.config.update(
    SECRET_KEY=_load_secret_key(),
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
    role          TEXT    NOT NULL DEFAULT 'user' CHECK (role IN ('user', 'admin')),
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
def close_db(exc=None):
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


def create_account(username, password, role="user"):
    db = get_db()
    db.execute(
        "INSERT INTO users (username, password_hash, role) VALUES (?, ?, ?)",
        (username, generate_password_hash(password), role),
    )
    db.commit()


def set_password(user_id, password):
    db = get_db()
    db.execute(
        "UPDATE users SET password_hash = ? WHERE id = ?",
        (generate_password_hash(password), user_id),
    )
    db.commit()


def validate_credentials(username, password):
    """Return a list of validation error messages (empty if valid)."""
    errors = []
    if not USERNAME_RE.match(username):
        errors.append(
            "Username must be 3-32 characters: letters, numbers, '.', '_' or '-'."
        )
    errors.extend(validate_password(password))
    return errors


def validate_password(password):
    if len(password) < MIN_PASSWORD_LENGTH:
        return [f"Password must be at least {MIN_PASSWORD_LENGTH} characters."]
    return []


# Run once at import so the schema exists however the app is started.
init_db()


# --------------------------------------------------------------------------
# CLI: flask --app app create-admin
# --------------------------------------------------------------------------

@app.cli.command("init-db")
def init_db_command():
    """Create the database tables if they don't exist."""
    init_db()
    click.echo(f"Database ready at {app.config['DATABASE']}")


@app.cli.command("create-admin")
@click.argument("username")
@click.password_option()
def create_admin_command(username, password):
    """Create an admin account, or promote/reset an existing one."""
    errors = validate_credentials(username, password)
    if errors:
        raise click.ClickException(" ".join(errors))
    existing = get_user_by_username(username)
    db = get_db()
    if existing:
        db.execute(
            "UPDATE users SET role = 'admin', password_hash = ? WHERE id = ?",
            (generate_password_hash(password), existing["id"]),
        )
        db.commit()
        click.echo(f"Updated '{username}': role set to admin and password changed.")
    else:
        create_account(username, password, role="admin")
        click.echo(f"Admin '{username}' created.")


def bootstrap_admin_from_env():
    """Optionally create an admin on startup from ADMIN_USERNAME/ADMIN_PASSWORD."""
    username = os.environ.get("ADMIN_USERNAME")
    password = os.environ.get("ADMIN_PASSWORD")
    if not (username and password):
        return
    with app.app_context():
        if get_user_by_username(username) is None:
            errors = validate_credentials(username, password)
            if errors:
                app.logger.error("ADMIN_* env vars invalid: %s", " ".join(errors))
                return
            create_account(username, password, role="admin")
            app.logger.info("Bootstrap admin '%s' created.", username)


bootstrap_admin_from_env()


# --------------------------------------------------------------------------
# Auth helpers & CSRF protection
# --------------------------------------------------------------------------

@app.before_request
def load_logged_in_user():
    user_id = session.get("user_id")
    g.user = get_user_by_id(user_id) if user_id is not None else None
    if user_id is not None and g.user is None:
        # Account no longer exists; drop the stale session.
        session.clear()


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
            flash("Please log in as an administrator.", "error")
            return redirect(url_for("admin_login"))
        if g.user["role"] != "admin":
            abort(403)
        return view(*args, **kwargs)
    return wrapped


def get_csrf_token():
    token = session.get("csrf_token")
    if token is None:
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
            abort(400, description="Invalid or missing CSRF token. Reload the page and try again.")


def start_session(user):
    session.clear()  # prevent session fixation
    session["user_id"] = user["id"]
    get_csrf_token()


# Used to keep login timing similar whether or not the username exists.
_DUMMY_HASH = generate_password_hash("timing-equaliser")


def authenticate(username, password):
    user = get_user_by_username(username)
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

        errors = validate_credentials(username, password)
        if password != confirm:
            errors.append("Passwords do not match.")
        if not errors and get_user_by_username(username) is not None:
            errors.append("That username is already taken.")

        if errors:
            for e in errors:
                flash(e, "error")
            return render_template("create_user.html", username=username), 400

        try:
            create_account(username, password)
        except sqlite3.IntegrityError:
            flash("That username is already taken.", "error")
            return render_template("create_user.html", username=username), 400

        flash("Account created. You can now log in.", "success")
        return redirect(url_for("login"))
    return render_template("create_user.html")


@app.route("/login", methods=["POST", "GET"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = authenticate(username, password)
        if user is None or user["role"] != "user":
            return render_template(
                "login.html", error="Wrong username or password", username=username
            ), 401
        start_session(user)
        return redirect(url_for("user"))
    if g.user is not None and g.user["role"] == "user":
        return redirect(url_for("user"))
    return render_template("login.html")


@app.route("/admin_login", methods=["POST", "GET"])
def admin_login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = authenticate(username, password)
        if user is None or user["role"] != "admin":
            return render_template(
                "admin_login.html", error="Wrong username or password", username=username
            ), 401
        start_session(user)
        return redirect(url_for("admin"))
    if g.user is not None and g.user["role"] == "admin":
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
    if g.user["role"] != "user":
        return redirect(url_for("admin"))
    return render_template("user.html", username=g.user["username"])


@app.route("/admin", methods=["GET"])
@admin_required
def admin():
    count = get_db().execute(
        "SELECT COUNT(*) FROM users WHERE role = 'user'"
    ).fetchone()[0]
    return render_template("admin.html", username=g.user["username"], user_count=count)


@app.route("/admin/reset_password", methods=["POST", "GET"])
@admin_required
def reset_password():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        confirm = request.form.get("confirm_password", "")

        target = get_user_by_username(username)
        errors = []
        if target is None or target["role"] != "user":
            errors.append(f"No user account named '{username}'.")
        errors.extend(validate_password(password))
        if password != confirm:
            errors.append("Passwords do not match.")

        if errors:
            for e in errors:
                flash(e, "error")
        else:
            set_password(target["id"], password)
            flash(f"Password for '{target['username']}' has been reset.", "success")
            return redirect(url_for("reset_password"))

    users = get_db().execute(
        "SELECT username, created_at FROM users WHERE role = 'user' ORDER BY username"
    ).fetchall()
    return render_template("admin_reset.html", users=users)


@app.errorhandler(400)
@app.errorhandler(403)
@app.errorhandler(404)
def handle_error(err):
    return render_template("error.html", error=err), err.code


if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")
