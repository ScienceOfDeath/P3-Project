import os
import re
import secrets
import sqlite3
from functools import wraps

import click
from flask import Flask, render_template, url_for, request, session, redirect, g, abort, flash
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__, instance_relative_config=True)

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

# The instance folder holds runtime data (database + secret key) and is kept
# outside of version control.
os.makedirs(app.instance_path, exist_ok=True)

app.config["DATABASE"] = os.environ.get(
    "DATABASE_PATH", os.path.join(app.instance_path, "app.db")
)


def _load_secret_key():
    """Use SECRET_KEY from the environment, otherwise a key persisted on disk so
    sessions stay valid across restarts."""
    env_key = os.environ.get("SECRET_KEY")
    if env_key:
        return env_key
    key_path = os.path.join(app.instance_path, "secret_key")
    if os.path.exists(key_path):
        with open(key_path, "r", encoding="utf-8") as f:
            key = f.read().strip()
            if key:
                return key
    key = secrets.token_hex(32)
    with open(key_path, "w", encoding="utf-8") as f:
        f.write(key)
    return key


app.config["SECRET_KEY"] = _load_secret_key()
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
# Set SESSION_COOKIE_SECURE=1 when serving over HTTPS.
app.config["SESSION_COOKIE_SECURE"] = os.environ.get("SESSION_COOKIE_SECURE") == "1"

USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,32}$")
MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 128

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
    if "db" not in g:
        g.db = sqlite3.connect(app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


@app.teardown_appcontext
def close_db(exception=None):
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


def create_account(username, password, is_admin=False):
    db = get_db()
    db.execute(
        "INSERT INTO users (username, password_hash, is_admin) VALUES (?, ?, ?)",
        (username, generate_password_hash(password), 1 if is_admin else 0),
    )
    db.commit()


def set_password(username, password):
    db = get_db()
    cur = db.execute(
        "UPDATE users SET password_hash = ? WHERE username = ?",
        (generate_password_hash(password), username),
    )
    db.commit()
    return cur.rowcount > 0


def verify_credentials(username, password):
    """Return the user row if username/password match, otherwise None."""
    user = get_user_by_username(username)
    if user is None:
        # Run a hash check anyway so response time doesn't reveal whether the
        # username exists.
        check_password_hash(_DUMMY_HASH, password)
        return None
    if check_password_hash(user["password_hash"], password):
        return user
    return None


_DUMMY_HASH = generate_password_hash(secrets.token_hex(16))


def validate_username(username):
    if not USERNAME_RE.match(username):
        return "Username must be 3-32 characters and contain only letters, numbers, '.', '_' or '-'."
    return None


def validate_password(password):
    if len(password) < MIN_PASSWORD_LENGTH:
        return f"Password must be at least {MIN_PASSWORD_LENGTH} characters long."
    if len(password) > MAX_PASSWORD_LENGTH:
        return f"Password must be at most {MAX_PASSWORD_LENGTH} characters long."
    return None


# Create the tables on startup so the app works without a separate setup step.
with app.app_context():
    init_db()


# ---------------------------------------------------------------------------
# CLI commands
# ---------------------------------------------------------------------------

@app.cli.command("init-db")
def init_db_command():
    """Create the database tables if they don't exist."""
    init_db()
    click.echo(f"Database initialised at {app.config['DATABASE']}")


@app.cli.command("create-admin")
@click.argument("username")
@click.password_option()
def create_admin_command(username, password):
    """Create an admin account (or promote/reset an existing one)."""
    error = validate_username(username) or validate_password(password)
    if error:
        raise click.ClickException(error)
    init_db()
    db = get_db()
    if get_user_by_username(username):
        db.execute(
            "UPDATE users SET is_admin = 1, password_hash = ? WHERE username = ?",
            (generate_password_hash(password), username),
        )
        db.commit()
        click.echo(f"Existing user '{username}' is now an admin with the new password.")
    else:
        create_account(username, password, is_admin=True)
        click.echo(f"Admin '{username}' created.")


# ---------------------------------------------------------------------------
# Security helpers: CSRF protection and login guards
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
            abort(400, description="Invalid or missing CSRF token. Please reload the page and try again.")


@app.after_request
def set_security_headers(response):
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "same-origin")
    return response


def start_session(user):
    # Clear the old session to prevent session fixation, then keep a fresh CSRF token.
    session.clear()
    session["user_id"] = user["id"]
    session["username"] = user["username"]
    session["is_admin"] = bool(user["is_admin"])
    get_csrf_token()


def current_user():
    """Reload the logged-in user from the database so deleted/demoted accounts lose access."""
    user_id = session.get("user_id")
    if user_id is None:
        return None
    return get_db().execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        user = current_user()
        if user is None:
            session.clear()
            flash("Please log in first.", "error")
            return redirect(url_for("login"))
        g.user = user
        return view(*args, **kwargs)
    return wrapped


def admin_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        user = current_user()
        if user is None or not user["is_admin"]:
            session.clear()
            flash("Please log in as an admin.", "error")
            return redirect(url_for("admin_login"))
        g.user = user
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
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        confirm = request.form.get("confirm_password", "")

        error = validate_username(username) or validate_password(password)
        if not error and password != confirm:
            error = "Passwords do not match."
        if not error and get_user_by_username(username):
            error = "That username is already taken."

        if error:
            return render_template("create_user.html", error=error, username=username), 400

        try:
            create_account(username, password)
        except sqlite3.IntegrityError:
            # Race condition: someone took the username between check and insert.
            return render_template("create_user.html", error="That username is already taken.", username=username), 400

        flash("Account created. You can now log in.", "success")
        return redirect(url_for("login"))

    return render_template("create_user.html")


@app.route("/user", methods=["GET"])
@login_required
def user():
    return render_template("user.html", username=g.user["username"], is_admin=bool(g.user["is_admin"]))


@app.route("/admin", methods=["GET"])
@admin_required
def admin():
    users = get_db().execute(
        "SELECT username, is_admin, created_at FROM users ORDER BY username COLLATE NOCASE"
    ).fetchall()
    return render_template("admin.html", username=g.user["username"], users=users)


@app.route("/login", methods=["POST", "GET"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = verify_credentials(username, password)
        if user is None:
            return render_template("login.html", error="Invalid username or password.", username=username), 401
        start_session(user)
        return redirect(url_for("user"))
    return render_template("login.html")


@app.route("/admin_login", methods=["POST", "GET"])
def admin_login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = verify_credentials(username, password)
        if user is None or not user["is_admin"]:
            return render_template("admin_login.html", error="Invalid admin username or password.", username=username), 401
        start_session(user)
        return redirect(url_for("admin"))
    return render_template("admin_login.html")


@app.route("/reset_password", methods=["POST", "GET"])
@admin_required
def reset_password():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        confirm = request.form.get("confirm_password", "")

        error = None
        if not username:
            error = "Please enter a username."
        else:
            error = validate_password(password)
        if not error and password != confirm:
            error = "Passwords do not match."

        if not error and not set_password(username, password):
            error = f"No user named '{username}' exists."

        if error:
            return render_template("reset_panel.html", error=error, username=username), 400

        flash(f"Password for '{username}' has been reset.", "success")
        return redirect(url_for("reset_password"))

    return render_template("reset_panel.html", username=request.args.get("username", ""))


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("index"))


@app.errorhandler(400)
def bad_request(e):
    return render_template("error.html", code=400, message=e.description), 400


@app.errorhandler(404)
def not_found(e):
    return render_template("error.html", code=404, message="Page not found."), 404


if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")
