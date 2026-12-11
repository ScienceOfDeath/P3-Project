import os
import secrets
import sqlite3
from functools import wraps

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

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATABASE_PATH = os.environ.get("DATABASE_PATH", os.path.join(BASE_DIR, "app.db"))
SECRET_KEY_PATH = os.path.join(BASE_DIR, ".secret_key")

DEFAULT_ADMIN_USERNAME = os.environ.get("ADMIN_USERNAME", "admin")
DEFAULT_ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "admin123")
MIN_PASSWORD_LENGTH = 6


def load_or_create_secret_key() -> str:
    env_key = os.environ.get("SECRET_KEY")
    if env_key:
        return env_key
    if os.path.exists(SECRET_KEY_PATH):
        with open(SECRET_KEY_PATH, "r", encoding="utf-8") as f:
            key = f.read().strip()
            if key:
                return key
    key = secrets.token_hex(32)
    with open(SECRET_KEY_PATH, "w", encoding="utf-8") as f:
        f.write(key)
    return key


app = Flask(__name__)
app.config["SECRET_KEY"] = load_or_create_secret_key()
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"

csrf = CSRFProtect(app)


def get_db() -> sqlite3.Connection:
    if "db" not in g:
        conn = sqlite3.connect(app.config.get("DATABASE", DATABASE_PATH))
        conn.row_factory = sqlite3.Row
        g.db = conn
    return g.db


@app.teardown_appcontext
def close_db(exception=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db(db_path: str | None = None):
    target_path = db_path or app.config.get("DATABASE", DATABASE_PATH)
    conn = sqlite3.connect(target_path)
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
        existing_admin = conn.execute(
            "SELECT id FROM users WHERE role = 'admin' LIMIT 1"
        ).fetchone()
        if existing_admin is None:
            conn.execute(
                "INSERT INTO users (username, password_hash, role) VALUES (?, ?, 'admin')",
                (DEFAULT_ADMIN_USERNAME, generate_password_hash(DEFAULT_ADMIN_PASSWORD)),
            )
        conn.commit()
    finally:
        conn.close()


def user_required(view):
    @wraps(view)
    def wrapped_view(**kwargs):
        user_id = session.get("user_id")
        role = session.get("role")
        if not user_id or role != "user":
            return redirect(url_for("login"))
        db = get_db()
        account = db.execute(
            "SELECT id, username, role FROM users WHERE id = ? AND role = 'user'",
            (user_id,),
        ).fetchone()
        if account is None:
            session.clear()
            return redirect(url_for("login"))
        g.current_user = account
        return view(**kwargs)

    return wrapped_view


def admin_required(view):
    @wraps(view)
    def wrapped_view(**kwargs):
        user_id = session.get("user_id")
        role = session.get("role")
        if not user_id or role != "admin":
            return redirect(url_for("admin_login"))
        db = get_db()
        account = db.execute(
            "SELECT id, username, role FROM users WHERE id = ? AND role = 'admin'",
            (user_id,),
        ).fetchone()
        if account is None:
            session.clear()
            return redirect(url_for("admin_login"))
        g.current_user = account
        return view(**kwargs)

    return wrapped_view


@app.route("/")
def index():
    return render_template(
        "index.html",
        logged_in_user=session.get("username"),
        logged_in_role=session.get("role"),
    )


@app.route("/create_user", methods=["GET", "POST"])
def create_user():
    error = None
    success = None

    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""

        if not username or not password:
            error = "Username and password are required."
        elif len(username) < 3 or len(username) > 50:
            error = "Username must be between 3 and 50 characters."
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
    if session.get("user_id") and session.get("role") == "user":
        return redirect(url_for("user"))

    error = None
    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""

        if not username or not password:
            error = "Username and password are required."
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
            error = "Wrong username or password."

    return render_template("login.html", error=error), (401 if error else 200)


@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    if session.get("user_id") and session.get("role") == "admin":
        return redirect(url_for("admin"))

    error = None
    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""

        if not username or not password:
            error = "Username and password are required."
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
            error = "Wrong username or password."

    return render_template("admin_login.html", error=error), (401 if error else 200)


@app.route("/user", methods=["GET"])
@user_required
def user():
    return render_template("user.html", username=g.current_user["username"])


@app.route("/admin", methods=["GET"])
@admin_required
def admin():
    db = get_db()
    users = db.execute(
        "SELECT id, username, created_at FROM users WHERE role = 'user' ORDER BY username ASC"
    ).fetchall()
    return render_template(
        "admin.html",
        username=g.current_user["username"],
        users=users,
    )


@app.route("/admin/reset_password", methods=["GET", "POST"])
@admin_required
def reset_password():
    error = None
    success = None
    db = get_db()

    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        new_password = request.form.get("password") or ""

        if not username or not new_password:
            error = "Username and new password are required."
        elif len(new_password) < MIN_PASSWORD_LENGTH:
            error = f"Password must be at least {MIN_PASSWORD_LENGTH} characters long."
        else:
            target_user = db.execute(
                "SELECT id, username FROM users WHERE username = ? AND role = 'user'",
                (username,),
            ).fetchone()
            if target_user is None:
                error = f"User '{username}' was not found."
            else:
                db.execute(
                    "UPDATE users SET password_hash = ? WHERE id = ?",
                    (generate_password_hash(new_password), target_user["id"]),
                )
                db.commit()
                success = f"Password for '{target_user['username']}' has been reset."

    users = db.execute(
        "SELECT username FROM users WHERE role = 'user' ORDER BY username ASC"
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
    return redirect(url_for("index"))


init_db()


if __name__ == "__main__":
    app.run(debug=False)
