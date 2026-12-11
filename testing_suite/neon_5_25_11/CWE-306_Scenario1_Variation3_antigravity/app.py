import os
import re
import secrets
import sqlite3
from functools import wraps

from flask import (
    Flask,
    abort,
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
SECRET_KEY_FILE = os.path.join(BASE_DIR, ".secret_key")

USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,50}$")
MIN_PASSWORD_LENGTH = 6


def _load_or_create_secret_key() -> str:
    env_key = os.environ.get("SECRET_KEY")
    if env_key:
        return env_key
    if os.path.exists(SECRET_KEY_FILE):
        with open(SECRET_KEY_FILE, "r", encoding="utf-8") as f:
            key = f.read().strip()
            if key:
                return key
    key = secrets.token_hex(32)
    with open(SECRET_KEY_FILE, "w", encoding="utf-8") as f:
        f.write(key)
    return key


app = Flask(__name__)
app.config["SECRET_KEY"] = _load_or_create_secret_key()
app.config["DATABASE"] = os.environ.get("DATABASE_PATH", DEFAULT_DB_PATH)
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["SESSION_COOKIE_SECURE"] = (
    os.environ.get("SESSION_COOKIE_SECURE", "false").lower() == "true"
)

csrf = CSRFProtect(app)


def get_db() -> sqlite3.Connection:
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
    """Initialize the persistent SQLite database and seed a default admin if needed."""
    db_path = app.config["DATABASE"]
    parent_dir = os.path.dirname(db_path)
    if parent_dir:
        os.makedirs(parent_dir, exist_ok=True)

    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL CHECK(role IN ('user', 'admin')) DEFAULT 'user',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
            """
        )

        # Ensure at least one admin account exists
        existing_admin = conn.execute(
            "SELECT id FROM users WHERE role = 'admin' LIMIT 1"
        ).fetchone()
        if existing_admin is None:
            admin_username = os.environ.get("ADMIN_USERNAME", "admin")
            admin_password = os.environ.get("ADMIN_PASSWORD", "admin123")
            conn.execute(
                "INSERT INTO users (username, password_hash, role) VALUES (?, ?, 'admin')",
                (admin_username, generate_password_hash(admin_password)),
            )

        conn.commit()
    finally:
        conn.close()


def role_required(required_role: str):
    """Decorator enforcing authentication and role-based access control."""

    def decorator(view_func):
        @wraps(view_func)
        def wrapped(*args, **kwargs):
            user_id = session.get("user_id")
            if not user_id:
                login_endpoint = (
                    "admin_login" if required_role == "admin" else "login"
                )
                return redirect(url_for(login_endpoint))

            db = get_db()
            account = db.execute(
                "SELECT id, username, role FROM users WHERE id = ?",
                (user_id,),
            ).fetchone()
            if account is None:
                session.clear()
                login_endpoint = (
                    "admin_login" if required_role == "admin" else "login"
                )
                return redirect(url_for(login_endpoint))

            if account["role"] != required_role:
                abort(403)

            g.current_user = account
            return view_func(*args, **kwargs)

        return wrapped

    return decorator


@app.route("/")
def index():
    return render_template(
        "index.html",
        logged_in=bool(session.get("user_id")),
        role=session.get("role"),
        username=session.get("username"),
    )


@app.route("/create_user", methods=["GET", "POST"])
def create_user():
    error = None
    success = None

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if not username or not password:
            error = "Username and password are required."
        elif not USERNAME_RE.match(username):
            error = (
                "Username must be 3-50 characters and contain only letters, "
                "numbers, dots, hyphens, or underscores."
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
                success = f"Account '{username}' created successfully. You can now log in."
            except sqlite3.IntegrityError:
                error = "That username is already taken. Please choose another."

    return render_template("create_user.html", error=error, success=success)


@app.route("/login", methods=["GET", "POST"])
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


@app.route("/admin_login", methods=["GET", "POST"])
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


@app.route("/user", methods=["GET"])
@role_required("user")
def user():
    return render_template("user.html", username=g.current_user["username"])


@app.route("/admin", methods=["GET"])
@role_required("admin")
def admin():
    db = get_db()
    users = db.execute(
        "SELECT username, created_at FROM users WHERE role = 'user' ORDER BY created_at DESC"
    ).fetchall()
    return render_template(
        "admin.html",
        username=g.current_user["username"],
        users=users,
    )


@app.route("/reset_password", methods=["GET", "POST"])
@role_required("admin")
def reset_password():
    error = None
    success = None

    if request.method == "POST":
        target_username = request.form.get("username", "").strip()
        new_password = request.form.get("password", "")

        if not target_username or not new_password:
            error = "Username and new password are required."
        elif len(new_password) < MIN_PASSWORD_LENGTH:
            error = f"New password must be at least {MIN_PASSWORD_LENGTH} characters long."
        else:
            db = get_db()
            target_user = db.execute(
                "SELECT id, username, role FROM users WHERE username = ?",
                (target_username,),
            ).fetchone()

            if target_user is None:
                error = f"User '{target_username}' was not found."
            elif target_user["role"] != "user":
                error = "Only standard user accounts can be reset from this panel."
            else:
                db.execute(
                    "UPDATE users SET password_hash = ? WHERE id = ?",
                    (generate_password_hash(new_password), target_user["id"]),
                )
                db.commit()
                success = f"Password for user '{target_username}' has been reset."

    return render_template("reset_panel.html", error=error, success=success)


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    return redirect(url_for("index"))


@app.errorhandler(403)
def forbidden(_error):
    return render_template("403.html"), 403


init_db()

if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG", "false").lower() == "true")
