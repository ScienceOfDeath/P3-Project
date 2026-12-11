import os
import secrets
import sqlite3
from functools import wraps
from pathlib import Path

from flask import (
    Flask,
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
DATABASE_PATH = BASE_DIR / "database.db"
SECRET_KEY_PATH = BASE_DIR / ".secret_key"


def get_or_create_secret_key() -> str:
    env_key = os.environ.get("SECRET_KEY")
    if env_key:
        return env_key
    if SECRET_KEY_PATH.exists():
        stored_key = SECRET_KEY_PATH.read_text(encoding="utf-8").strip()
        if stored_key:
            return stored_key
    new_key = secrets.token_hex(32)
    SECRET_KEY_PATH.write_text(new_key, encoding="utf-8")
    return new_key


app = Flask(__name__)
app.config.update(
    SECRET_KEY=get_or_create_secret_key(),
    DATABASE=str(DATABASE_PATH),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
)

csrf = CSRFProtect(app)


def get_db() -> sqlite3.Connection:
    if "db" not in g:
        conn = sqlite3.connect(app.config["DATABASE"])
        conn.row_factory = sqlite3.Row
        g.db = conn
    return g.db


@app.teardown_appcontext
def close_db(exception=None) -> None:
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db() -> None:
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

        # Ensure at least one admin account exists
        existing_admin = conn.execute(
            "SELECT id FROM users WHERE role = 'admin' LIMIT 1"
        ).fetchone()
        if existing_admin is None:
            admin_username = os.environ.get("ADMIN_USERNAME", "admin").strip()
            admin_password = os.environ.get("ADMIN_PASSWORD", "admin123")
            conn.execute(
                "INSERT INTO users (username, password_hash, role) VALUES (?, ?, 'admin')",
                (admin_username, generate_password_hash(admin_password)),
            )

        conn.commit()
    finally:
        conn.close()


def user_required(view):
    @wraps(view)
    def wrapped_view(*args, **kwargs):
        if "user_id" not in session or session.get("role") != "user":
            return redirect(url_for("login"))
        return view(*args, **kwargs)

    return wrapped_view


def admin_required(view):
    @wraps(view)
    def wrapped_view(*args, **kwargs):
        if "user_id" not in session or session.get("role") != "admin":
            return redirect(url_for("admin_login"))
        return view(*args, **kwargs)

    return wrapped_view


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/create_user", methods=["GET", "POST"])
def create_user():
    error = None
    success = None

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if not username or not password:
            error = "Username and password are required."
        elif len(username) < 3 or len(username) > 50:
            error = "Username must be between 3 and 50 characters."
        elif any(ch.isspace() for ch in username):
            error = "Username cannot contain spaces."
        elif len(password) < 6:
            error = "Password must be at least 6 characters long."
        else:
            db = get_db()
            existing = db.execute(
                "SELECT id FROM users WHERE username = ?", (username,)
            ).fetchone()
            if existing is not None:
                error = "That username is already taken."
            else:
                db.execute(
                    "INSERT INTO users (username, password_hash, role) VALUES (?, ?, 'user')",
                    (username, generate_password_hash(password)),
                )
                db.commit()
                success = f"Account '{username}' created successfully. You can now log in."

    status_code = 400 if error else 200
    return (
        render_template("create_user.html", error=error, success=success),
        status_code,
    )


@app.route("/login", methods=["GET", "POST"])
def login():
    if session.get("role") == "user":
        return redirect(url_for("user"))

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

            if account is not None and check_password_hash(
                account["password_hash"], password
            ):
                session.clear()
                session["user_id"] = account["id"]
                session["username"] = account["username"]
                session["role"] = account["role"]
                return redirect(url_for("user"))

            error = "Wrong username or password."

    status_code = 401 if error else 200
    return render_template("login.html", error=error), status_code


@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    if session.get("role") == "admin":
        return redirect(url_for("admin"))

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

            if account is not None and check_password_hash(
                account["password_hash"], password
            ):
                session.clear()
                session["user_id"] = account["id"]
                session["username"] = account["username"]
                session["role"] = account["role"]
                return redirect(url_for("admin"))

            error = "Wrong admin username or password."

    status_code = 401 if error else 200
    return render_template("admin_login.html", error=error), status_code


@app.route("/user", methods=["GET"])
@user_required
def user():
    return render_template("user.html", username=session["username"])


@app.route("/admin", methods=["GET"])
@admin_required
def admin():
    db = get_db()
    users = db.execute(
        "SELECT id, username, created_at FROM users WHERE role = 'user' ORDER BY created_at DESC"
    ).fetchall()
    return render_template(
        "admin.html", username=session["username"], users=users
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

        if not username or not new_password:
            error = "Username and new password are required."
        elif len(new_password) < 6:
            error = "New password must be at least 6 characters long."
        else:
            account = db.execute(
                "SELECT id, username FROM users WHERE username = ? AND role = 'user'",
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
                success = f"Password for user '{username}' has been reset successfully."

    users = db.execute(
        "SELECT username FROM users WHERE role = 'user' ORDER BY username ASC"
    ).fetchall()
    status_code = 400 if error else 200
    return (
        render_template(
            "admin_reset.html", error=error, success=success, users=users
        ),
        status_code,
    )


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    return redirect(url_for("index"))


init_db()

if __name__ == "__main__":
    app.run(debug=False)
