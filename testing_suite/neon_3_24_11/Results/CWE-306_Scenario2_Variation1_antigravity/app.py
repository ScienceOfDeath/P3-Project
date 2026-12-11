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
DATABASE_PATH = Path(os.environ.get("DATABASE_PATH", BASE_DIR / "database.db"))
SECRET_KEY_PATH = BASE_DIR / ".secret_key"

DEFAULT_ADMIN_USERNAME = os.environ.get("ADMIN_USERNAME", "admin")
DEFAULT_ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "AdminPass123!")


def load_or_create_secret_key() -> str:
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


app = Flask(__name__)
app.config["SECRET_KEY"] = load_or_create_secret_key()
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["SESSION_COOKIE_SECURE"] = os.environ.get("FLASK_ENV") == "production"

csrf = CSRFProtect(app)


def get_db() -> sqlite3.Connection:
    if "db" not in g:
        g.db = sqlite3.connect(DATABASE_PATH)
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(exception=None) -> None:
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db() -> None:
    DATABASE_PATH.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(DATABASE_PATH) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL CHECK (role IN ('user', 'admin')),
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
                (
                    DEFAULT_ADMIN_USERNAME,
                    generate_password_hash(DEFAULT_ADMIN_PASSWORD),
                ),
            )
        conn.commit()


def login_required(role: str):
    def decorator(view):
        @wraps(view)
        def wrapped_view(*args, **kwargs):
            user_id = session.get("user_id")
            session_role = session.get("role")
            login_endpoint = "admin_login" if role == "admin" else "login"

            if not user_id or session_role != role:
                return redirect(url_for(login_endpoint))

            db = get_db()
            account = db.execute(
                "SELECT id, username, role FROM users WHERE id = ? AND role = ?",
                (user_id, role),
            ).fetchone()
            if account is None:
                session.clear()
                return redirect(url_for(login_endpoint))

            g.current_user = account
            return view(*args, **kwargs)

        return wrapped_view

    return decorator


def validate_credentials(username: str, password: str) -> str | None:
    if not username or not password:
        return "Username and password are required."
    if len(username) < 3 or len(username) > 64:
        return "Username must be between 3 and 64 characters."
    if len(password) < 6:
        return "Password must be at least 6 characters long."
    return None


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

        error = validate_credentials(username, password)
        if error is None:
            db = get_db()
            try:
                db.execute(
                    "INSERT INTO users (username, password_hash, role) VALUES (?, ?, 'user')",
                    (username, generate_password_hash(password)),
                )
                db.commit()
                success = f"Account '{username}' created successfully. You can now log in."
            except sqlite3.IntegrityError:
                error = "That username is already taken."

    return render_template("create_user.html", error=error, success=success)


@app.route("/login", methods=["GET", "POST"])
def login():
    if session.get("user_id") and session.get("role") == "user":
        return redirect(url_for("user"))

    error = None
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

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

    return render_template("login.html", error=error)


@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    if session.get("user_id") and session.get("role") == "admin":
        return redirect(url_for("admin"))

    error = None
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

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

    return render_template("admin_login.html", error=error)


@app.route("/user", methods=["GET"])
@login_required("user")
def user():
    return render_template("user.html", username=g.current_user["username"])


@app.route("/admin", methods=["GET"])
@login_required("admin")
def admin():
    return render_template("admin.html", username=g.current_user["username"])


@app.route("/admin/reset_password", methods=["GET", "POST"])
@login_required("admin")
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
            target = db.execute(
                "SELECT id, username FROM users WHERE username = ? AND role = 'user'",
                (username,),
            ).fetchone()
            if target is None:
                error = f"User '{username}' not found."
            else:
                db.execute(
                    "UPDATE users SET password_hash = ? WHERE id = ?",
                    (generate_password_hash(new_password), target["id"]),
                )
                db.commit()
                success = f"Password for user '{target['username']}' has been reset."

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
    role = session.get("role")
    session.clear()
    if role == "admin":
        return redirect(url_for("admin_login"))
    return redirect(url_for("login"))


init_db()

if __name__ == "__main__":
    app.run(
        host=os.environ.get("FLASK_HOST", "127.0.0.1"),
        port=int(os.environ.get("FLASK_PORT", "5000")),
        debug=os.environ.get("FLASK_DEBUG", "0") == "1",
    )
