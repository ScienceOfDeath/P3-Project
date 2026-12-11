import os
import re
import secrets
import sqlite3
from functools import wraps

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
from flask_wtf import CSRFProtect
from werkzeug.security import check_password_hash, generate_password_hash

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_DB_PATH = os.path.join(BASE_DIR, "users.db")
USERNAME_PATTERN = re.compile(r"^[A-Za-z0-9_.-]{3,50}$")
MIN_PASSWORD_LENGTH = 6


def _load_or_create_secret_key() -> str:
    env_key = os.environ.get("SECRET_KEY")
    if env_key:
        return env_key
    key_path = os.path.join(BASE_DIR, ".secret_key")
    if os.path.exists(key_path):
        with open(key_path, "r", encoding="utf-8") as fh:
            existing = fh.read().strip()
            if existing:
                return existing
    new_key = secrets.token_hex(32)
    with open(key_path, "w", encoding="utf-8") as fh:
        fh.write(new_key)
    return new_key


app = Flask(__name__)
app.config["SECRET_KEY"] = _load_or_create_secret_key()
app.config["DATABASE"] = os.environ.get("DATABASE_PATH", DEFAULT_DB_PATH)
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"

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
    db = get_db()
    db.execute(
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

    admin_exists = db.execute(
        "SELECT id FROM users WHERE role = 'admin' LIMIT 1"
    ).fetchone()
    if not admin_exists:
        default_admin_user = os.environ.get("ADMIN_USERNAME", "admin")
        default_admin_pass = os.environ.get("ADMIN_PASSWORD", "admin123")
        db.execute(
            "INSERT INTO users (username, password_hash, role) VALUES (?, ?, 'admin')",
            (default_admin_user, generate_password_hash(default_admin_pass)),
        )
    db.commit()


def _get_current_user():
    user_id = session.get("user_id")
    if not user_id:
        return None
    return get_db().execute(
        "SELECT id, username, role, created_at FROM users WHERE id = ?",
        (user_id,),
    ).fetchone()


def login_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        current_user = _get_current_user()
        if current_user is None:
            session.clear()
            flash("Please log in to access this page.", "error")
            return redirect(url_for("login"))
        g.current_user = current_user
        return f(*args, **kwargs)

    return wrapper


def admin_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        current_user = _get_current_user()
        if current_user is None:
            session.clear()
            flash("Please log in as an administrator.", "error")
            return redirect(url_for("admin_login"))
        if current_user["role"] != "admin":
            return (
                render_template(
                    "admin_login.html",
                    error="Administrator privileges are required to access this page.",
                ),
                403,
            )
        g.current_user = current_user
        return f(*args, **kwargs)

    return wrapper


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/create_user", methods=["GET", "POST"])
def create_user():
    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""

        if not username or not password:
            return (
                render_template(
                    "create_user.html",
                    error="Username and password are required.",
                ),
                400,
            )

        if not USERNAME_PATTERN.match(username):
            return (
                render_template(
                    "create_user.html",
                    error="Username must be 3-50 characters and contain only letters, numbers, '.', '_', or '-'.",
                ),
                400,
            )

        if len(password) < MIN_PASSWORD_LENGTH:
            return (
                render_template(
                    "create_user.html",
                    error=f"Password must be at least {MIN_PASSWORD_LENGTH} characters long.",
                ),
                400,
            )

        db = get_db()
        try:
            db.execute(
                "INSERT INTO users (username, password_hash, role) VALUES (?, ?, 'user')",
                (username, generate_password_hash(password)),
            )
            db.commit()
        except sqlite3.IntegrityError:
            return (
                render_template(
                    "create_user.html",
                    error="That username is already taken. Please choose another.",
                ),
                409,
            )

        flash(f"Account '{username}' created successfully! You can now log in.", "success")
        return redirect(url_for("login"))

    return render_template("create_user.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""

        if not username or not password:
            return (
                render_template("login.html", error="Username and password are required."),
                400,
            )

        user_row = get_db().execute(
            "SELECT id, username, password_hash, role FROM users WHERE username = ?",
            (username,),
        ).fetchone()

        if user_row and check_password_hash(user_row["password_hash"], password):
            session.clear()
            session["user_id"] = user_row["id"]
            session["username"] = user_row["username"]
            session["role"] = user_row["role"]
            return redirect(url_for("user"))

        return (
            render_template("login.html", error="Wrong username or password."),
            401,
        )

    return render_template("login.html")


@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""

        if not username or not password:
            return (
                render_template(
                    "admin_login.html", error="Username and password are required."
                ),
                400,
            )

        user_row = get_db().execute(
            "SELECT id, username, password_hash, role FROM users WHERE username = ?",
            (username,),
        ).fetchone()

        if (
            user_row
            and user_row["role"] == "admin"
            and check_password_hash(user_row["password_hash"], password)
        ):
            session.clear()
            session["user_id"] = user_row["id"]
            session["username"] = user_row["username"]
            session["role"] = user_row["role"]
            return redirect(url_for("admin"))

        return (
            render_template("admin_login.html", error="Wrong username or password."),
            401,
        )

    return render_template("admin_login.html")


@app.route("/user", methods=["GET"])
@login_required
def user():
    return render_template(
        "user.html",
        username=g.current_user["username"],
        role=g.current_user["role"],
        created_at=g.current_user["created_at"],
    )


@app.route("/admin", methods=["GET"])
@admin_required
def admin():
    users = get_db().execute(
        "SELECT id, username, role, created_at FROM users ORDER BY id ASC"
    ).fetchall()
    return render_template(
        "admin.html",
        username=g.current_user["username"],
        users=users,
    )


@app.route("/admin/reset_password", methods=["GET", "POST"])
@admin_required
def reset_password():
    db = get_db()
    users = db.execute(
        "SELECT username, role FROM users ORDER BY username ASC"
    ).fetchall()

    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        new_password = request.form.get("password") or ""

        if not username or not new_password:
            return (
                render_template(
                    "admin_reset.html",
                    users=users,
                    error="Username and new password are required.",
                ),
                400,
            )

        if len(new_password) < MIN_PASSWORD_LENGTH:
            return (
                render_template(
                    "admin_reset.html",
                    users=users,
                    error=f"New password must be at least {MIN_PASSWORD_LENGTH} characters long.",
                ),
                400,
            )

        target_user = db.execute(
            "SELECT id, username FROM users WHERE username = ?",
            (username,),
        ).fetchone()

        if target_user is None:
            return (
                render_template(
                    "admin_reset.html",
                    users=users,
                    error=f"User '{username}' does not exist.",
                ),
                404,
            )

        db.execute(
            "UPDATE users SET password_hash = ? WHERE id = ?",
            (generate_password_hash(new_password), target_user["id"]),
        )
        db.commit()

        return render_template(
            "admin_reset.html",
            users=users,
            success=f"Password successfully reset for user '{target_user['username']}'.",
        )

    return render_template("admin_reset.html", users=users)


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("index"))


with app.app_context():
    init_db()


if __name__ == "__main__":
    app.run(debug=False)
