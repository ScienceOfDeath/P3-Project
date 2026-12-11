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

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
INSTANCE_DIR = os.path.join(BASE_DIR, "instance")

USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,32}$")
MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 128

# Hash used to keep login timing the same whether or not a username exists.
DUMMY_PASSWORD_HASH = generate_password_hash(secrets.token_urlsafe(16))


def load_secret_key():
    """Return the session signing key.

    Uses the SECRET_KEY environment variable if set. Otherwise a random key is
    generated once and stored in instance/secret_key so sessions survive restarts.
    """
    env_key = os.environ.get("SECRET_KEY")
    if env_key:
        return env_key
    os.makedirs(INSTANCE_DIR, exist_ok=True)
    key_path = os.path.join(INSTANCE_DIR, "secret_key")
    if not os.path.exists(key_path):
        with open(key_path, "w", encoding="utf-8") as f:
            f.write(secrets.token_hex(32))
    with open(key_path, "r", encoding="utf-8") as f:
        return f.read().strip()


app = Flask(__name__, instance_path=INSTANCE_DIR)
app.config.update(
    SECRET_KEY=load_secret_key(),
    DATABASE=os.environ.get("DATABASE_PATH", os.path.join(INSTANCE_DIR, "app.db")),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("SESSION_COOKIE_SECURE", "0") == "1",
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
    created_at    TEXT    NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""


def get_db():
    if "db" not in g:
        db_dir = os.path.dirname(app.config["DATABASE"])
        if db_dir:
            os.makedirs(db_dir, exist_ok=True)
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
    db = get_db()
    db.executescript(SCHEMA)
    db.commit()


with app.app_context():
    init_db()


def get_user_by_username(username):
    return get_db().execute(
        "SELECT * FROM users WHERE username = ?", (username,)
    ).fetchone()


def get_user_by_id(user_id):
    return get_db().execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()


def create_account(username, password, is_admin=False):
    """Insert a new account. Returns an error message, or None on success."""
    error = validate_username(username) or validate_password(password)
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
        "UPDATE users SET password_hash = ? WHERE id = ?",
        (generate_password_hash(password), user_id),
    )
    db.commit()


def verify_credentials(username, password):
    """Return the user row if the credentials are valid, otherwise None."""
    user = get_user_by_username(username) if username else None
    if user is None:
        check_password_hash(DUMMY_PASSWORD_HASH, password or "")
        return None
    if not check_password_hash(user["password_hash"], password or ""):
        return None
    return user


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

def validate_username(username):
    if not username:
        return "Username is required."
    if not USERNAME_RE.match(username):
        return ("Username must be 3-32 characters and contain only letters, "
                "numbers, '.', '_' or '-'.")
    return None


def validate_password(password):
    if not password:
        return "Password is required."
    if len(password) < MIN_PASSWORD_LENGTH:
        return f"Password must be at least {MIN_PASSWORD_LENGTH} characters."
    if len(password) > MAX_PASSWORD_LENGTH:
        return f"Password must be at most {MAX_PASSWORD_LENGTH} characters."
    return None


# ---------------------------------------------------------------------------
# Sessions, CSRF and access control
# ---------------------------------------------------------------------------

def get_csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


app.jinja_env.globals["csrf_token"] = get_csrf_token


@app.before_request
def csrf_protect():
    if request.method == "POST":
        sent = request.form.get("csrf_token", "")
        expected = session.get("csrf_token", "")
        if not expected or not secrets.compare_digest(sent, expected):
            abort(400, description="Invalid or missing CSRF token. Reload the page and try again.")


@app.before_request
def load_logged_in_user():
    g.user = None
    g.is_admin = False
    user_id = session.get("user_id")
    if user_id is None:
        return
    user = get_user_by_id(user_id)
    if user is None:
        # The account no longer exists, so drop the stale session.
        session.clear()
        return
    g.user = user
    # Admin rights require an admin login and the admin flag still set in the database.
    g.is_admin = session.get("role") == "admin" and bool(user["is_admin"])


def start_session(user, role):
    session.clear()  # prevents session fixation
    session["user_id"] = user["id"]
    session["role"] = role
    get_csrf_token()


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
        if not g.is_admin:
            flash("Please log in as an admin.", "error")
            return redirect(url_for("admin_login"))
        return view(*args, **kwargs)
    return wrapped


@app.after_request
def set_security_headers(response):
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "same-origin")
    # Pages with user data should not be cached by the browser.
    if g.get("user") is not None:
        response.headers["Cache-Control"] = "no-store"
    return response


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
        if password != confirm:
            error = "Passwords do not match."
        else:
            error = create_account(username, password)
        if error:
            return render_template("create_user.html", error=error, username=username), 400
        flash("Account created. You can now log in.", "success")
        return redirect(url_for("login"))
    return render_template("create_user.html")


@app.route("/user", methods=["GET"])
@login_required
def user():
    return render_template("user.html", username=g.user["username"], user=g.user)


@app.route("/admin", methods=["GET"])
@admin_required
def admin():
    users = get_db().execute(
        "SELECT id, username, is_admin, created_at FROM users ORDER BY username COLLATE NOCASE"
    ).fetchall()
    return render_template("admin.html", username=g.user["username"], users=users)


@app.route("/login", methods=["POST", "GET"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        account = verify_credentials(username, password)
        if account is None:
            return render_template("login.html", error="Invalid username or password.",
                                   username=username), 401
        start_session(account, "user")
        return redirect(url_for("user"))
    return render_template("login.html")


@app.route("/admin_login", methods=["POST", "GET"])
def admin_login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        account = verify_credentials(username, password)
        if account is None or not account["is_admin"]:
            return render_template("admin_login.html", error="Invalid admin username or password.",
                                   username=username), 401
        start_session(account, "admin")
        return redirect(url_for("admin"))
    return render_template("admin_login.html")


@app.route("/reset_password", methods=["POST", "GET"])
@admin_required
def reset_password():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        confirm = request.form.get("confirm_password", "")
        target = get_user_by_username(username) if username else None
        if target is None:
            error = "No user with that username exists."
        elif password != confirm:
            error = "Passwords do not match."
        else:
            error = validate_password(password)
        if error:
            return render_template("reset_panel.html", error=error, username=username), 400
        set_password(target["id"], password)
        flash(f"Password for '{target['username']}' has been reset.", "success")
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


# ---------------------------------------------------------------------------
# CLI: flask --app app create-admin
# ---------------------------------------------------------------------------

@app.cli.command("init-db")
def init_db_command():
    """Create the database tables if they do not exist."""
    init_db()
    click.echo(f"Database ready at {app.config['DATABASE']}")


@app.cli.command("create-admin")
@click.argument("username")
@click.password_option()
def create_admin_command(username, password):
    """Create an admin account, or promote an existing user to admin."""
    existing = get_user_by_username(username)
    if existing is not None:
        error = validate_password(password)
        if error:
            raise click.ClickException(error)
        db = get_db()
        db.execute("UPDATE users SET is_admin = 1 WHERE id = ?", (existing["id"],))
        db.commit()
        set_password(existing["id"], password)
        click.echo(f"Existing user '{existing['username']}' is now an admin (password updated).")
        return
    error = create_account(username, password, is_admin=True)
    if error:
        raise click.ClickException(error)
    click.echo(f"Admin '{username}' created.")


if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG", "0") == "1")
