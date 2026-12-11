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
    """Use SECRET_KEY from the environment, otherwise a key persisted in the
    instance folder so sessions survive restarts."""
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
    SESSION_COOKIE_SECURE=os.environ.get("SESSION_COOKIE_SECURE", "0") == "1",
)

USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,32}$")
MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 128

# Used to keep login timing similar whether or not the username exists.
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
    created_at    TEXT    NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at    TEXT    NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(exc):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    db_dir = os.path.dirname(os.path.abspath(app.config["DATABASE"]))
    os.makedirs(db_dir, exist_ok=True)
    with sqlite3.connect(app.config["DATABASE"]) as conn:
        conn.executescript(SCHEMA)


def get_user_by_username(username):
    return get_db().execute(
        "SELECT * FROM users WHERE username = ?", (username,)
    ).fetchone()


def get_user_by_id(user_id):
    return get_db().execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()


def create_account(username, password, is_admin=False):
    """Insert a new account. Returns None on success or an error message."""
    error = validate_credentials(username, password)
    if error:
        return error
    db = get_db()
    try:
        db.execute(
            "INSERT INTO users (username, password_hash, is_admin) VALUES (?, ?, ?)",
            (username, generate_password_hash(password), 1 if is_admin else 0),
        )
        db.commit()
    except sqlite3.IntegrityError:
        return "That username is already taken."
    return None


def set_password(user_id, password):
    db = get_db()
    db.execute(
        "UPDATE users SET password_hash = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
        (generate_password_hash(password), user_id),
    )
    db.commit()


def validate_password(password):
    if len(password) < MIN_PASSWORD_LENGTH:
        return f"Password must be at least {MIN_PASSWORD_LENGTH} characters."
    if len(password) > MAX_PASSWORD_LENGTH:
        return f"Password must be at most {MAX_PASSWORD_LENGTH} characters."
    return None


def validate_credentials(username, password):
    if not USERNAME_RE.match(username or ""):
        return "Username must be 3-32 characters: letters, numbers, '.', '_' or '-'."
    return validate_password(password or "")


def authenticate(username, password, admin):
    """Return the user row if credentials are valid for the requested role."""
    user = get_user_by_username(username) if username else None
    if user is None:
        check_password_hash(_DUMMY_HASH, password or "")
        return None
    if not check_password_hash(user["password_hash"], password or ""):
        return None
    if bool(user["is_admin"]) != admin:
        return None
    return user


# Create tables on startup so the app works with `python app.py` or `flask run`.
init_db()

# ---------------------------------------------------------------------------
# CSRF protection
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
            abort(400, description="Invalid or missing CSRF token. Reload the page and try again.")


# ---------------------------------------------------------------------------
# Session helpers / access control
# ---------------------------------------------------------------------------


def login_session(user):
    session.clear()  # prevent session fixation, drop any previous role
    session["user_id"] = user["id"]
    session["username"] = user["username"]
    session["is_admin"] = bool(user["is_admin"])


def current_user():
    """Return the logged-in user row, or None. Revalidates against the DB so
    deleted accounts or role changes take effect immediately."""
    if "current_user" in g:
        return g.current_user
    user = None
    user_id = session.get("user_id")
    if user_id is not None:
        user = get_user_by_id(user_id)
        if user is None:
            session.clear()
    g.current_user = user
    return user


@app.context_processor
def inject_user():
    return {"current_user": current_user()}


def user_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        user = current_user()
        if user is None or user["is_admin"]:
            flash("Please log in as a user to continue.", "error")
            return redirect(url_for("login"))
        return view(*args, **kwargs)

    return wrapped


def admin_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        user = current_user()
        if user is None or not user["is_admin"]:
            flash("Please log in as an admin to continue.", "error")
            return redirect(url_for("admin_login"))
        return view(*args, **kwargs)

    return wrapped


@app.after_request
def security_headers(response):
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "same-origin")
    # Pages with personal data / forms should not be cached by the browser.
    response.headers.setdefault("Cache-Control", "no-store")
    return response


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/create_user", methods=["POST", "GET"])
def create_user():
    username = ""
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        confirm = request.form.get("confirm_password", "")
        if password != confirm:
            error = "Passwords do not match."
        else:
            error = create_account(username, password)
        if error:
            return render_template("create_user.html", error=error, username=username), 400
        flash("Account created. You can now log in.", "success")
        return redirect(url_for("login"))
    return render_template("create_user.html", username=username)


@app.route("/login", methods=["POST", "GET"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = authenticate(username, password, admin=False)
        if user is None:
            return render_template(
                "login.html", error="Wrong username or password", username=username
            ), 401
        login_session(user)
        return redirect(url_for("user"))
    return render_template("login.html")


@app.route("/admin_login", methods=["POST", "GET"])
def admin_login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = authenticate(username, password, admin=True)
        if user is None:
            return render_template(
                "admin_login.html", error="Wrong username or password", username=username
            ), 401
        login_session(user)
        return redirect(url_for("admin"))
    return render_template("admin_login.html")


@app.route("/logout", methods=["POST"])
def logout():
    was_admin = session.get("is_admin", False)
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("admin_login" if was_admin else "login"))


@app.route("/user", methods=["GET"])
@user_required
def user():
    return render_template("user.html", username=current_user()["username"])


@app.route("/admin", methods=["GET"])
@admin_required
def admin():
    users = get_db().execute(
        "SELECT username, created_at FROM users WHERE is_admin = 0 ORDER BY username"
    ).fetchall()
    return render_template("admin.html", username=current_user()["username"], users=users)


@app.route("/admin/reset_password", methods=["POST", "GET"])
@admin_required
def reset_password():
    users = get_db().execute(
        "SELECT username FROM users WHERE is_admin = 0 ORDER BY username"
    ).fetchall()
    selected = request.args.get("username", "")

    if request.method == "POST":
        selected = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        confirm = request.form.get("confirm_password", "")
        target = get_user_by_username(selected) if selected else None

        error = None
        if target is None or target["is_admin"]:
            error = "No such user."
        elif password != confirm:
            error = "Passwords do not match."
        else:
            error = validate_password(password)

        if error:
            return render_template(
                "admin_reset.html", users=users, selected=selected, error=error
            ), 400

        set_password(target["id"], password)
        flash(f"Password for '{target['username']}' has been reset.", "success")
        return redirect(url_for("reset_password"))

    return render_template("admin_reset.html", users=users, selected=selected)


@app.errorhandler(400)
@app.errorhandler(404)
@app.errorhandler(405)
def http_error(err):
    return render_template("error.html", error=err), err.code


# ---------------------------------------------------------------------------
# CLI commands
# ---------------------------------------------------------------------------


@app.cli.command("init-db")
def init_db_command():
    """Create the database tables (safe to run repeatedly)."""
    init_db()
    click.echo(f"Database initialised at {app.config['DATABASE']}")


@app.cli.command("create-admin")
@click.argument("username")
@click.password_option()
def create_admin_command(username, password):
    """Create an admin account."""
    error = create_account(username, password, is_admin=True)
    if error:
        raise click.ClickException(error)
    click.echo(f"Admin '{username}' created.")


def _bootstrap_admin_from_env():
    """Optionally create an admin on startup from ADMIN_USERNAME / ADMIN_PASSWORD."""
    username = os.environ.get("ADMIN_USERNAME")
    password = os.environ.get("ADMIN_PASSWORD")
    if not (username and password):
        return
    with app.app_context():
        if get_user_by_username(username) is None:
            error = create_account(username, password, is_admin=True)
            if error:
                app.logger.error("Could not create admin from environment: %s", error)
            else:
                app.logger.info("Admin '%s' created from environment.", username)


_bootstrap_admin_from_env()


if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")
