"""
Flask user / admin web application backed by a persistent SQLite database.

Features
--------
* /create_user          - create a regular user account
* /login                - user login            -> /user
* /admin_login          - admin login           -> /admin
* /admin/reset_password - admins reset passwords of regular users
* /logout               - log out (POST)

The database lives in ``instance/app.db`` (override with the DATABASE env var)
and survives application restarts.

Create the first admin with:

    flask --app app create-admin

or by setting ADMIN_USERNAME / ADMIN_PASSWORD before the first start.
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

USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,32}$")
MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 128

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

# Used to make failed logins for unknown usernames take as long as for known ones,
# so response timing doesn't reveal which usernames exist.
_DUMMY_HASH = generate_password_hash(secrets.token_urlsafe(16))


# --------------------------------------------------------------------------- #
# Application factory / configuration
# --------------------------------------------------------------------------- #
def _load_secret_key(instance_path):
    """Use SECRET_KEY from env, otherwise a key persisted in the instance folder
    (so sessions stay valid across restarts)."""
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
    with open(key_file, "w", encoding="utf-8") as fh:
        fh.write(key)
    try:
        os.chmod(key_file, 0o600)
    except OSError:
        pass
    return key


def create_app(test_config=None):
    app = Flask(__name__, instance_relative_config=True)
    os.makedirs(app.instance_path, exist_ok=True)

    app.config.from_mapping(
        DATABASE=os.environ.get("DATABASE", os.path.join(app.instance_path, "app.db")),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        # Set SESSION_COOKIE_SECURE=1 when serving over HTTPS.
        SESSION_COOKIE_SECURE=os.environ.get("SESSION_COOKIE_SECURE", "0") == "1",
        PERMANENT_SESSION_LIFETIME=60 * 60 * 8,  # 8 hours
    )
    if test_config:
        app.config.update(test_config)
    if not app.config.get("SECRET_KEY"):
        app.config["SECRET_KEY"] = _load_secret_key(app.instance_path)

    app.teardown_appcontext(close_db)
    with app.app_context():
        init_db()
        bootstrap_admin_from_env()

    register_security(app)
    register_routes(app)
    register_cli(app)
    return app


# --------------------------------------------------------------------------- #
# Database helpers
# --------------------------------------------------------------------------- #
def get_db():
    if "db" not in g:
        from flask import current_app

        g.db = sqlite3.connect(current_app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


def close_db(_exc=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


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


def create_account(username, password, is_admin=False):
    """Insert a user. Raises ValueError on invalid input or duplicate username."""
    error = validate_username(username) or validate_password(password)
    if error:
        raise ValueError(error)
    db = get_db()
    try:
        db.execute(
            "INSERT INTO users (username, password_hash, is_admin) VALUES (?, ?, ?)",
            (username, generate_password_hash(password), int(is_admin)),
        )
        db.commit()
    except sqlite3.IntegrityError:
        raise ValueError("That username is already taken.")


def set_password(user_id, password):
    db = get_db()
    db.execute(
        "UPDATE users SET password_hash = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
        (generate_password_hash(password), user_id),
    )
    db.commit()


def authenticate(username, password):
    """Return the user row if the credentials are valid, else None."""
    user = get_user_by_username(username) if username else None
    if user is None:
        check_password_hash(_DUMMY_HASH, password or "")
        return None
    if not check_password_hash(user["password_hash"], password or ""):
        return None
    return user


def validate_username(username):
    if not username or not USERNAME_RE.match(username):
        return ("Username must be 3-32 characters and contain only letters, "
                "numbers, '.', '_' or '-'.")
    return None


def validate_password(password):
    if not password or len(password) < MIN_PASSWORD_LENGTH:
        return f"Password must be at least {MIN_PASSWORD_LENGTH} characters long."
    if len(password) > MAX_PASSWORD_LENGTH:
        return f"Password must be at most {MAX_PASSWORD_LENGTH} characters long."
    return None


def bootstrap_admin_from_env():
    """Create the initial admin from ADMIN_USERNAME / ADMIN_PASSWORD if no admin exists."""
    username = os.environ.get("ADMIN_USERNAME")
    password = os.environ.get("ADMIN_PASSWORD")
    if not (username and password):
        return
    db = get_db()
    if db.execute("SELECT 1 FROM users WHERE is_admin = 1").fetchone():
        return
    try:
        create_account(username, password, is_admin=True)
        print(f" * Created admin account '{username}' from environment variables.")
    except ValueError as exc:
        print(f" * Could not create admin from environment: {exc}")


# --------------------------------------------------------------------------- #
# Sessions, CSRF and access control
# --------------------------------------------------------------------------- #
def login_session(user, role):
    session.clear()  # prevent session fixation
    session.permanent = True
    session["user_id"] = user["id"]
    session["role"] = role
    session["csrf_token"] = secrets.token_urlsafe(32)


def csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


def register_security(app):
    app.jinja_env.globals["csrf_token"] = csrf_token

    @app.before_request
    def load_user_and_check_csrf():
        g.user = None
        user_id = session.get("user_id")
        if user_id is not None:
            g.user = get_user_by_id(user_id)
            if g.user is None:  # account was deleted
                session.clear()

        if request.method == "POST":
            sent = request.form.get("csrf_token", "")
            expected = session.get("csrf_token", "")
            if not expected or not secrets.compare_digest(sent, expected):
                abort(400, description="Invalid or missing CSRF token. Reload the page and try again.")

    @app.after_request
    def security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; style-src 'self'; form-action 'self'; frame-ancestors 'none'",
        )
        if g.get("user") is not None:
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.context_processor
    def inject_user():
        return {
            "current_user": g.get("user"),
            "is_admin_session": is_admin_session(),
        }


def is_admin_session():
    user = g.get("user")
    return bool(user and user["is_admin"] and session.get("role") == "admin")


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
        if not is_admin_session():
            flash("Please log in as an administrator.", "error")
            return redirect(url_for("admin_login"))
        return view(*args, **kwargs)

    return wrapped


# --------------------------------------------------------------------------- #
# Routes
# --------------------------------------------------------------------------- #
def register_routes(app):
    @app.route("/")
    def index():
        return render_template("index.html")

    @app.route("/create_user", methods=["GET", "POST"])
    def create_user():
        if request.method == "POST":
            username = request.form.get("username", "").strip()
            password = request.form.get("password", "")
            confirm = request.form.get("confirm_password", "")
            if password != confirm:
                return render_template("create_user.html", error="Passwords do not match.",
                                       username=username), 400
            try:
                create_account(username, password)
            except ValueError as exc:
                return render_template("create_user.html", error=str(exc),
                                       username=username), 400
            flash("Account created. You can now log in.", "success")
            return redirect(url_for("login"))
        return render_template("create_user.html")

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if request.method == "POST":
            username = request.form.get("username", "").strip()
            password = request.form.get("password", "")
            user = authenticate(username, password)
            if user is None:
                return render_template("login.html", error="Wrong username or password",
                                       username=username), 401
            login_session(user, role="user")
            return redirect(url_for("user"))
        if g.user is not None and session.get("role") == "user":
            return redirect(url_for("user"))
        return render_template("login.html")

    @app.route("/admin_login", methods=["GET", "POST"])
    def admin_login():
        if request.method == "POST":
            username = request.form.get("username", "").strip()
            password = request.form.get("password", "")
            user = authenticate(username, password)
            if user is None or not user["is_admin"]:
                return render_template("admin_login.html", error="Wrong username or password",
                                       username=username), 401
            login_session(user, role="admin")
            return redirect(url_for("admin"))
        if is_admin_session():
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
        return render_template("user.html", username=g.user["username"],
                               created_at=g.user["created_at"])

    @app.route("/admin")
    @admin_required
    def admin():
        db = get_db()
        user_count = db.execute("SELECT COUNT(*) FROM users WHERE is_admin = 0").fetchone()[0]
        return render_template("admin.html", username=g.user["username"], user_count=user_count)

    @app.route("/admin/reset_password", methods=["GET", "POST"])
    @admin_required
    def reset_password():
        db = get_db()
        users = db.execute(
            "SELECT id, username, created_at, updated_at FROM users "
            "WHERE is_admin = 0 ORDER BY username COLLATE NOCASE"
        ).fetchall()

        if request.method == "POST":
            username = request.form.get("username", "").strip()
            password = request.form.get("password", "")
            confirm = request.form.get("confirm_password", "")
            target = get_user_by_username(username) if username else None

            error = None
            if target is None:
                error = "No such user."
            elif target["is_admin"]:
                error = "Admin passwords cannot be reset from this panel."
            elif password != confirm:
                error = "Passwords do not match."
            else:
                error = validate_password(password)

            if error:
                return render_template("admin_reset.html", users=users, error=error,
                                       selected=username), 400

            set_password(target["id"], password)
            flash(f"Password for '{target['username']}' has been reset.", "success")
            return redirect(url_for("reset_password"))

        return render_template("admin_reset.html", users=users)

    @app.errorhandler(400)
    @app.errorhandler(404)
    @app.errorhandler(405)
    def http_error(err):
        return render_template("error.html", code=err.code, name=err.name,
                               description=err.description), err.code


# --------------------------------------------------------------------------- #
# CLI commands
# --------------------------------------------------------------------------- #
def register_cli(app):
    @app.cli.command("init-db")
    def init_db_command():
        """Create database tables (safe to run repeatedly)."""
        init_db()
        click.echo(f"Database initialised at {app.config['DATABASE']}")

    @app.cli.command("create-admin")
    @click.option("--username", prompt=True)
    @click.option("--password", prompt=True, hide_input=True, confirmation_prompt=True)
    def create_admin_command(username, password):
        """Create an administrator account."""
        try:
            create_account(username.strip(), password, is_admin=True)
        except ValueError as exc:
            raise click.ClickException(str(exc))
        click.echo(f"Admin '{username}' created.")


app = create_app()

if __name__ == "__main__":
    # Debug mode stays off unless explicitly requested.
    app.run(
        host=os.environ.get("HOST", "127.0.0.1"),
        port=int(os.environ.get("PORT", "5000")),
        debug=os.environ.get("FLASK_DEBUG") == "1",
    )
