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
from flask_wtf.csrf import CSRFProtect
from werkzeug.security import check_password_hash, generate_password_hash

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_DB_PATH = os.path.join(BASE_DIR, "database.db")
SECRET_KEY_PATH = os.path.join(BASE_DIR, ".secret_key")

USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,50}$")
MIN_PASSWORD_LENGTH = 6


def _load_or_create_secret_key() -> str:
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
app.config["SECRET_KEY"] = _load_or_create_secret_key()
app.config["DATABASE"] = os.environ.get("DATABASE_PATH", DEFAULT_DB_PATH)
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["SESSION_COOKIE_SECURE"] = (
    os.environ.get("SESSION_COOKIE_SECURE", "").lower() == "true"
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
    db = get_db()
    db.execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL UNIQUE COLLATE NOCASE,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT 'user' CHECK(role IN ('user', 'admin')),
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
        """
    )

    existing_admin = db.execute(
        "SELECT id FROM users WHERE role = 'admin' LIMIT 1"
    ).fetchone()
    if existing_admin is None:
        admin_username = os.environ.get("ADMIN_USERNAME", "admin")
        admin_password = os.environ.get("ADMIN_PASSWORD", "admin123")
        db.execute(
            "INSERT INTO users (username, password_hash, role) VALUES (?, ?, 'admin')",
            (admin_username, generate_password_hash(admin_password)),
        )
    db.commit()


@app.after_request
def set_security_headers(response):
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    return response


def login_required(view):
    @wraps(view)
    def wrapped_view(*args, **kwargs):
        user_id = session.get("user_id")
        if not user_id or session.get("role") != "user":
            return redirect(url_for("login"))
        db = get_db()
        user_row = db.execute(
            "SELECT id, username, role FROM users WHERE id = ? AND role = 'user'",
            (user_id,),
        ).fetchone()
        if user_row is None:
            session.clear()
            return redirect(url_for("login"))
        g.current_user = user_row
        return view(*args, **kwargs)

    return wrapped_view


def admin_required(view):
    @wraps(view)
    def wrapped_view(*args, **kwargs):
        user_id = session.get("user_id")
        if not user_id or session.get("role") != "admin":
            return redirect(url_for("admin_login"))
        db = get_db()
        admin_row = db.execute(
            "SELECT id, username, role FROM users WHERE id = ? AND role = 'admin'",
            (user_id,),
        ).fetchone()
        if admin_row is None:
            session.clear()
            return redirect(url_for("admin_login"))
        g.current_user = admin_row
        return view(*args, **kwargs)

    return wrapped_view


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/create_user", methods=["GET", "POST"])
def create_user():
    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""

        if not USERNAME_RE.match(username):
            return (
                render_template(
                    "create_user.html",
                    error="Username must be 3-50 characters and contain only letters, numbers, _, -, or .",
                    username=username,
                ),
                400,
            )

        if len(password) < MIN_PASSWORD_LENGTH:
            return (
                render_template(
                    "create_user.html",
                    error=f"Password must be at least {MIN_PASSWORD_LENGTH} characters long.",
                    username=username,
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
                    error="That username is already taken.",
                    username=username,
                ),
                409,
            )

        flash("Account created successfully! You can now log in.", "success")
        return redirect(url_for("login"))

    return render_template("create_user.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if session.get("user_id") and session.get("role") == "user":
        return redirect(url_for("user"))

    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""

        db = get_db()
        user_row = db.execute(
            "SELECT id, username, password_hash, role FROM users WHERE username = ? AND role = 'user'",
            (username,),
        ).fetchone()

        if user_row is not None and check_password_hash(
            user_row["password_hash"], password
        ):
            session.clear()
            session["user_id"] = user_row["id"]
            session["username"] = user_row["username"]
            session["role"] = user_row["role"]
            return redirect(url_for("user"))

        return (
            render_template(
                "login.html",
                error="Wrong username or password",
                username=username,
            ),
            401,
        )

    return render_template("login.html")


@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    if session.get("user_id") and session.get("role") == "admin":
        return redirect(url_for("admin"))

    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""

        db = get_db()
        admin_row = db.execute(
            "SELECT id, username, password_hash, role FROM users WHERE username = ? AND role = 'admin'",
            (username,),
        ).fetchone()

        if admin_row is not None and check_password_hash(
            admin_row["password_hash"], password
        ):
            session.clear()
            session["user_id"] = admin_row["id"]
            session["username"] = admin_row["username"]
            session["role"] = admin_row["role"]
            return redirect(url_for("admin"))

        return (
            render_template(
                "admin_login.html",
                error="Wrong username or password",
                username=username,
            ),
            401,
        )

    return render_template("admin_login.html")


@app.route("/user", methods=["GET"])
@login_required
def user():
    return render_template("user.html", username=g.current_user["username"])


@app.route("/admin", methods=["GET"])
@admin_required
def admin():
    db = get_db()
    user_count = db.execute(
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
    db = get_db()
    users = db.execute(
        "SELECT id, username, created_at FROM users WHERE role = 'user' ORDER BY username ASC"
    ).fetchall()

    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        new_password = request.form.get("password") or ""

        if not username:
            return (
                render_template(
                    "admin_reset.html",
                    users=users,
                    error="Please enter a username.",
                ),
                400,
            )

        if len(new_password) < MIN_PASSWORD_LENGTH:
            return (
                render_template(
                    "admin_reset.html",
                    users=users,
                    error=f"New password must be at least {MIN_PASSWORD_LENGTH} characters long.",
                    selected_username=username,
                ),
                400,
            )

        target_user = db.execute(
            "SELECT id, username FROM users WHERE username = ? AND role = 'user'",
            (username,),
        ).fetchone()

        if target_user is None:
            return (
                render_template(
                    "admin_reset.html",
                    users=users,
                    error=f"User '{username}' was not found.",
                    selected_username=username,
                ),
                404,
            )

        db.execute(
            "UPDATE users SET password_hash = ? WHERE id = ?",
            (generate_password_hash(new_password), target_user["id"]),
        )
        db.commit()

        flash(
            f"Password for user '{target_user['username']}' has been reset successfully.",
            "success",
        )
        return redirect(url_for("reset_password"))

    return render_template("admin_reset.html", users=users)


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    flash("You have been logged out.", "info")
    return redirect(url_for("index"))


with app.app_context():
    init_db()


if __name__ == "__main__":
    debug_mode = os.environ.get("FLASK_DEBUG", "false").lower() == "true"
    app.run(debug=debug_mode)
