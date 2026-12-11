import os
import re
import secrets
import sqlite3
from functools import wraps
from pathlib import Path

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

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_DB_PATH = BASE_DIR / "database.db"
SECRET_KEY_PATH = BASE_DIR / ".secret_key"

USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,50}$")
MIN_PASSWORD_LENGTH = 8

csrf = CSRFProtect()


def _load_or_create_secret_key() -> str:
    env_key = os.environ.get("SECRET_KEY")
    if env_key:
        return env_key
    if SECRET_KEY_PATH.exists():
        stored = SECRET_KEY_PATH.read_text(encoding="utf-8").strip()
        if stored:
            return stored
    generated = secrets.token_hex(32)
    SECRET_KEY_PATH.write_text(generated, encoding="utf-8")
    return generated


def get_db() -> sqlite3.Connection:
    if "db" not in g:
        db_path = app.config["DATABASE"]
        conn = sqlite3.connect(db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        g.db = conn
    return g.db


def close_db(exception=None) -> None:
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db() -> None:
    db_path = Path(app.config["DATABASE"])
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL DEFAULT 'user' CHECK(role IN ('user', 'admin')),
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        conn.commit()

        existing_admin = conn.execute(
            "SELECT id FROM users WHERE role = 'admin' LIMIT 1"
        ).fetchone()
        if existing_admin is None:
            admin_username = os.environ.get("ADMIN_USERNAME", "admin").strip() or "admin"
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
                    f"[INIT] Created initial admin account '{admin_username}' "
                    f"with generated password: {admin_password}"
                )
            else:
                print(f"[INIT] Created initial admin account '{admin_username}' from environment.")
    finally:
        conn.close()


app = Flask(__name__)
app.config["SECRET_KEY"] = _load_or_create_secret_key()
app.config["DATABASE"] = os.environ.get("DATABASE_PATH", str(DEFAULT_DB_PATH))
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["SESSION_COOKIE_SECURE"] = (
    os.environ.get("SESSION_COOKIE_SECURE", "false").lower() == "true"
)

csrf.init_app(app)
app.teardown_appcontext(close_db)


@app.after_request
def add_security_headers(response):
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    return response


def get_current_user():
    user_id = session.get("user_id")
    if not user_id:
        return None
    return get_db().execute(
        "SELECT id, username, role FROM users WHERE id = ?",
        (user_id,),
    ).fetchone()


def user_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        current_user = get_current_user()
        if current_user is None or current_user["role"] != "user":
            session.clear()
            flash("Please log in as a user to access that page.", "error")
            return redirect(url_for("login"))
        g.current_user = current_user
        return view(*args, **kwargs)

    return wrapped


def admin_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        current_user = get_current_user()
        if current_user is None or current_user["role"] != "admin":
            session.clear()
            flash("Please log in as an administrator to access that page.", "error")
            return redirect(url_for("admin_login"))
        g.current_user = current_user
        return view(*args, **kwargs)

    return wrapped


@app.route("/")
def index():
    current_user = get_current_user()
    return render_template("index.html", current_user=current_user)


@app.route("/create_user", methods=["GET", "POST"])
def create_user():
    error = None
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if not USERNAME_RE.match(username):
            error = (
                "Username must be 3–50 characters and contain only letters, "
                "numbers, dots, underscores, or hyphens."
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
            except sqlite3.IntegrityError:
                error = "That username is already taken. Please choose another."
            else:
                flash("Account created successfully! You can now log in.", "success")
                return redirect(url_for("login"))

    return render_template("create_user.html", error=error)


@app.route("/login", methods=["GET", "POST"])
def login():
    error = None
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        user = get_db().execute(
            "SELECT id, username, password_hash, role FROM users WHERE username = ? AND role = 'user'",
            (username,),
        ).fetchone()

        if user is not None and check_password_hash(user["password_hash"], password):
            session.clear()
            session["user_id"] = user["id"]
            session["username"] = user["username"]
            session["role"] = user["role"]
            return redirect(url_for("user"))

        error = "Wrong username or password."

    return render_template("login.html", error=error)


@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    error = None
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        admin_user = get_db().execute(
            "SELECT id, username, password_hash, role FROM users WHERE username = ? AND role = 'admin'",
            (username,),
        ).fetchone()

        if admin_user is not None and check_password_hash(admin_user["password_hash"], password):
            session.clear()
            session["user_id"] = admin_user["id"]
            session["username"] = admin_user["username"]
            session["role"] = admin_user["role"]
            return redirect(url_for("admin"))

        error = "Wrong username or password."

    return render_template("admin_login.html", error=error)


@app.route("/user", methods=["GET"])
@user_required
def user():
    return render_template("user.html", username=g.current_user["username"])


@app.route("/admin", methods=["GET"])
@admin_required
def admin():
    user_count = get_db().execute(
        "SELECT COUNT(*) AS count FROM users WHERE role = 'user'"
    ).fetchone()["count"]
    return render_template(
        "admin.html",
        username=g.current_user["username"],
        user_count=user_count,
    )


@app.route("/admin/reset_password", methods=["GET", "POST"])
@admin_required
def reset_password():
    error = None
    success = None
    db = get_db()

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        new_password = request.form.get("password", "")

        if not username:
            error = "Please enter a username."
        elif len(new_password) < MIN_PASSWORD_LENGTH:
            error = f"New password must be at least {MIN_PASSWORD_LENGTH} characters long."
        else:
            target = db.execute(
                "SELECT id, username FROM users WHERE username = ? AND role = 'user'",
                (username,),
            ).fetchone()
            if target is None:
                error = f"No user account found with username '{username}'."
            else:
                db.execute(
                    "UPDATE users SET password_hash = ? WHERE id = ?",
                    (generate_password_hash(new_password), target["id"]),
                )
                db.commit()
                success = f"Password successfully reset for user '{target['username']}'."

    users = db.execute(
        "SELECT username, created_at FROM users WHERE role = 'user' ORDER BY username ASC"
    ).fetchall()
    return render_template(
        "admin_reset.html",
        error=error,
        success=success,
        users=users,
    )


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("index"))


@app.cli.command("create-admin")
@click.option("--username", prompt=True, help="Admin username.")
@click.option(
    "--password",
    prompt=True,
    hide_input=True,
    confirmation_prompt=True,
    help="Admin password.",
)
def create_admin_command(username: str, password: str) -> None:
    """Create a new admin user or update an existing admin's password."""
    username = username.strip()
    if not USERNAME_RE.match(username):
        raise click.ClickException(
            "Username must be 3–50 characters (letters, numbers, dots, underscores, hyphens)."
        )
    if len(password) < MIN_PASSWORD_LENGTH:
        raise click.ClickException(
            f"Password must be at least {MIN_PASSWORD_LENGTH} characters long."
        )

    init_db()
    conn = sqlite3.connect(app.config["DATABASE"])
    try:
        existing = conn.execute(
            "SELECT id, role FROM users WHERE username = ?", (username,)
        ).fetchone()
        if existing:
            conn.execute(
                "UPDATE users SET password_hash = ?, role = 'admin' WHERE id = ?",
                (generate_password_hash(password), existing[0]),
            )
            conn.commit()
            click.echo(f"Updated admin account '{username}'.")
        else:
            conn.execute(
                "INSERT INTO users (username, password_hash, role) VALUES (?, ?, 'admin')",
                (username, generate_password_hash(password)),
            )
            conn.commit()
            click.echo(f"Created admin account '{username}'.")
    finally:
        conn.close()


init_db()


if __name__ == "__main__":
    debug_mode = os.environ.get("FLASK_DEBUG", "false").lower() == "true"
    app.run(debug=debug_mode)
