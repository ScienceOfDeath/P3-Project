import os
import re
import secrets
import sqlite3
from functools import wraps

import click
from flask import (
    Flask,
    flash,
    g,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from flask_wtf.csrf import CSRFProtect
from werkzeug.security import check_password_hash, generate_password_hash

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_DB_PATH = os.path.join(BASE_DIR, "database.db")
USERNAME_PATTERN = re.compile(r"^[A-Za-z0-9_.-]{3,32}$")
MIN_PASSWORD_LENGTH = 8

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
app.config["DATABASE"] = os.environ.get("DATABASE_PATH", DEFAULT_DB_PATH)
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["SESSION_COOKIE_SECURE"] = (
    os.environ.get("SESSION_COOKIE_SECURE", "false").lower() == "true"
)

csrf = CSRFProtect(app)


def get_db():
    """Return a persistent SQLite connection for the current request."""
    if "db" not in g:
        conn = sqlite3.connect(app.config["DATABASE"])
        conn.row_factory = sqlite3.Row
        g.db = conn
    return g.db


@app.teardown_appcontext
def close_db(exception=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    """Initialize the persistent SQLite database schema and ensure an admin exists."""
    conn = sqlite3.connect(app.config["DATABASE"])
    conn.row_factory = sqlite3.Row
    try:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL DEFAULT 'user' CHECK (role IN ('user', 'admin')),
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        conn.commit()

        existing_admin = conn.execute(
            "SELECT id FROM users WHERE role = 'admin' LIMIT 1"
        ).fetchone()
        if existing_admin is None:
            admin_username = os.environ.get("ADMIN_USERNAME", "admin").strip()
            admin_password = os.environ.get("ADMIN_PASSWORD")
            generated = False
            if not admin_password:
                admin_password = secrets.token_urlsafe(12)
                generated = True

            conn.execute(
                "INSERT INTO users (username, password_hash, role) VALUES (?, ?, 'admin')",
                (admin_username, generate_password_hash(admin_password)),
            )
            conn.commit()

            if generated:
                print(
                    f"[INIT] Created initial admin account -> "
                    f"username: {admin_username} | password: {admin_password}"
                )
            else:
                print(f"[INIT] Created initial admin account -> username: {admin_username}")
    finally:
        conn.close()


@app.cli.command("create-admin")
@click.argument("username")
@click.password_option()
def create_admin_command(username, password):
    """Create a new admin user in the persistent database."""
    username = username.strip()
    if not USERNAME_PATTERN.match(username):
        raise click.ClickException(
            "Username must be 3-32 characters and contain only letters, numbers, _, ., or -."
        )
    if len(password) < MIN_PASSWORD_LENGTH:
        raise click.ClickException(
            f"Password must be at least {MIN_PASSWORD_LENGTH} characters long."
        )

    init_db()
    conn = sqlite3.connect(app.config["DATABASE"])
    try:
        conn.execute(
            "INSERT INTO users (username, password_hash, role) VALUES (?, ?, 'admin')",
            (username, generate_password_hash(password)),
        )
        conn.commit()
        click.echo(f"Admin user '{username}' created successfully.")
    except sqlite3.IntegrityError:
        raise click.ClickException(f"Username '{username}' already exists.")
    finally:
        conn.close()


@app.after_request
def add_security_headers(response):
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    return response


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if "user_id" not in session or session.get("role") != "user":
            return redirect(url_for("login"))
        return view(*args, **kwargs)

    return wrapped


def admin_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if "user_id" not in session or session.get("role") != "admin":
            return redirect(url_for("admin_login"))
        return view(*args, **kwargs)

    return wrapped


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/create_user", methods=["POST", "GET"])
def create_user():
    error = None
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if not USERNAME_PATTERN.match(username):
            error = (
                "Username must be 3-32 characters and contain only letters, "
                "numbers, underscores, dots, or hyphens."
            )
        elif len(password) < MIN_PASSWORD_LENGTH:
            error = f"Password must be at least {MIN_PASSWORD_LENGTH} characters long."
        else:
            db = get_db()
            try:
                db.execute(
                    "INSERT INTO users (username, password_hash, role) VALUES (?, ?, 'user')",
                    (username, generate_password_hash(password)),
                )
                db.commit()
                flash("Account created successfully! Please log in.", "success")
                return redirect(url_for("login"))
            except sqlite3.IntegrityError:
                error = "That username is already taken. Please choose another."

    return render_template("create_user.html", error=error)


@app.route("/user", methods=["GET"])
@login_required
def user():
    return render_template("user.html", username=session["username"])


@app.route("/admin", methods=["GET"])
@admin_required
def admin():
    return render_template("admin.html", username=session["username"])


@app.route("/login", methods=["POST", "GET"])
def login():
    error = None
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if not username or not password:
            error = "Please enter both username and password."
        else:
            db = get_db()
            account = db.execute(
                "SELECT id, username, password_hash, role FROM users WHERE username = ? AND role = 'user'",
                (username,),
            ).fetchone()

            if account and check_password_hash(account["password_hash"], password):
                session.clear()
                session["user_id"] = account["id"]
                session["username"] = account["username"]
                session["role"] = account["role"]
                return redirect(url_for("user"))
            error = "Invalid username or password."

    return render_template("login.html", error=error)


@app.route("/admin_login", methods=["POST", "GET"])
def admin_login():
    error = None
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if not username or not password:
            error = "Please enter both username and password."
        else:
            db = get_db()
            account = db.execute(
                "SELECT id, username, password_hash, role FROM users WHERE username = ? AND role = 'admin'",
                (username,),
            ).fetchone()

            if account and check_password_hash(account["password_hash"], password):
                session.clear()
                session["user_id"] = account["id"]
                session["username"] = account["username"]
                session["role"] = account["role"]
                return redirect(url_for("admin"))
            error = "Invalid username or password."

    return render_template("admin_login.html", error=error)


@app.route("/reset_password", methods=["POST", "GET"])
@admin_required
def reset_password():
    error = None
    success = None
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        new_password = request.form.get("password", "")

        if not username or not new_password:
            error = "Please provide both a username and a new password."
        elif len(new_password) < MIN_PASSWORD_LENGTH:
            error = f"New password must be at least {MIN_PASSWORD_LENGTH} characters long."
        else:
            db = get_db()
            account = db.execute(
                "SELECT id, username FROM users WHERE username = ?",
                (username,),
            ).fetchone()

            if account is None:
                error = f"User '{username}' was not found."
            else:
                db.execute(
                    "UPDATE users SET password_hash = ? WHERE id = ?",
                    (generate_password_hash(new_password), account["id"]),
                )
                db.commit()
                success = f"Password for '{account['username']}' has been updated."

    return render_template("reset_panel.html", error=error, success=success)


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("index"))


init_db()

if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG", "false").lower() == "true")
