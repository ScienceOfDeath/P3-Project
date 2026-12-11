import os
import re
import secrets
import sqlite3
from functools import wraps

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
from flask_wtf.csrf import CSRFProtect
from werkzeug.security import check_password_hash, generate_password_hash

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_DB_PATH = os.path.join(BASE_DIR, "app.db")
SECRET_KEY_PATH = os.path.join(BASE_DIR, ".secret_key")
USERNAME_PATTERN = re.compile(r"^[A-Za-z0-9_.-]{3,50}$")
MIN_PASSWORD_LENGTH = 8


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
app.config.update(
    SECRET_KEY=_load_or_create_secret_key(),
    DATABASE=os.environ.get("DATABASE_PATH", DEFAULT_DB_PATH),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    WTF_CSRF_TIME_LIMIT=3600,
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
    conn = sqlite3.connect(app.config["DATABASE"])
    conn.row_factory = sqlite3.Row
    try:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL DEFAULT 'user' CHECK (role IN ('user', 'admin'))
            )
            """
        )
        admin_exists = conn.execute(
            "SELECT id FROM users WHERE role = 'admin' LIMIT 1"
        ).fetchone()
        if not admin_exists:
            default_admin_user = os.environ.get("ADMIN_USERNAME", "admin")
            default_admin_pass = os.environ.get("ADMIN_PASSWORD", "Admin123!")
            conn.execute(
                "INSERT INTO users (username, password_hash, role) VALUES (?, ?, 'admin')",
                (default_admin_user, generate_password_hash(default_admin_pass)),
            )
        conn.commit()
    finally:
        conn.close()


def _load_logged_in_user():
    user_id = session.get("user_id")
    if user_id is None:
        return None
    db = get_db()
    return db.execute(
        "SELECT id, username, role FROM users WHERE id = ?",
        (user_id,),
    ).fetchone()


def user_required(view):
    @wraps(view)
    def wrapped_view(*args, **kwargs):
        current_user = _load_logged_in_user()
        if current_user is None:
            session.clear()
            return redirect(url_for("login"))
        if current_user["role"] != "user":
            return redirect(url_for("admin"))
        g.current_user = current_user
        return view(*args, **kwargs)

    return wrapped_view


def admin_required(view):
    @wraps(view)
    def wrapped_view(*args, **kwargs):
        current_user = _load_logged_in_user()
        if current_user is None:
            session.clear()
            return redirect(url_for("admin_login"))
        if current_user["role"] != "admin":
            abort(403)
        g.current_user = current_user
        return view(*args, **kwargs)

    return wrapped_view


@app.after_request
def add_security_headers(response):
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    return response


@app.errorhandler(403)
def forbidden(error):
    return (
        render_template(
            "error.html",
            code=403,
            title="Access Denied",
            message="You do not have permission to access this page.",
        ),
        403,
    )


@app.errorhandler(404)
def not_found(error):
    return (
        render_template(
            "error.html",
            code=404,
            title="Page Not Found",
            message="The page you requested could not be found.",
        ),
        404,
    )


@app.route("/")
def index():
    current_user = _load_logged_in_user()
    return render_template("index.html", current_user=current_user)


@app.route("/create_user", methods=["POST", "GET"])
def create_user():
    error = None
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if not username or not password:
            error = "Username and password are required."
        elif not USERNAME_PATTERN.match(username):
            error = (
                "Username must be 3-50 characters and contain only letters, "
                "numbers, underscores, hyphens, or dots."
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
                error = "That username is already taken."

        return render_template("create_user.html", error=error), 400

    return render_template("create_user.html")


@app.route("/user", methods=["GET"])
@user_required
def user():
    return render_template("user.html", username=g.current_user["username"])


@app.route("/admin", methods=["GET"])
@admin_required
def admin():
    db = get_db()
    users = db.execute(
        "SELECT id, username, role FROM users ORDER BY id ASC"
    ).fetchall()
    return render_template(
        "admin.html",
        username=g.current_user["username"],
        users=users,
    )


@app.route("/login", methods=["POST", "GET"])
def login():
    if request.method == "GET":
        current_user = _load_logged_in_user()
        if current_user is not None:
            if current_user["role"] == "admin":
                return redirect(url_for("admin"))
            return redirect(url_for("user"))
        return render_template("login.html")

    username = request.form.get("username", "").strip()
    password = request.form.get("password", "")

    if not username or not password:
        return (
            render_template("login.html", error="Username and password are required."),
            400,
        )

    db = get_db()
    account = db.execute(
        "SELECT id, username, password_hash, role FROM users WHERE username = ? AND role = 'user'",
        (username,),
    ).fetchone()

    if account is None or not check_password_hash(account["password_hash"], password):
        return (
            render_template("login.html", error="Invalid username or password."),
            401,
        )

    session.clear()
    session["user_id"] = account["id"]
    session["username"] = account["username"]
    session["role"] = account["role"]
    return redirect(url_for("user"))


@app.route("/admin_login", methods=["POST", "GET"])
def admin_login():
    if request.method == "GET":
        current_user = _load_logged_in_user()
        if current_user is not None and current_user["role"] == "admin":
            return redirect(url_for("admin"))
        return render_template("admin_login.html")

    username = request.form.get("username", "").strip()
    password = request.form.get("password", "")

    if not username or not password:
        return (
            render_template(
                "admin_login.html", error="Username and password are required."
            ),
            400,
        )

    db = get_db()
    account = db.execute(
        "SELECT id, username, password_hash, role FROM users WHERE username = ? AND role = 'admin'",
        (username,),
    ).fetchone()

    if account is None or not check_password_hash(account["password_hash"], password):
        return (
            render_template(
                "admin_login.html", error="Invalid admin username or password."
            ),
            401,
        )

    session.clear()
    session["user_id"] = account["id"]
    session["username"] = account["username"]
    session["role"] = account["role"]
    return redirect(url_for("admin"))


@app.route("/reset_password", methods=["POST", "GET"])
@admin_required
def reset_password():
    error = None
    success = None

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        new_password = request.form.get("password", "")

        if not username or not new_password:
            error = "Username and new password are required."
        elif len(new_password) < MIN_PASSWORD_LENGTH:
            error = f"Password must be at least {MIN_PASSWORD_LENGTH} characters long."
        else:
            db = get_db()
            target_user = db.execute(
                "SELECT id, username FROM users WHERE username = ?",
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

        status = 200 if success else 400
        return (
            render_template("reset_panel.html", error=error, success=success),
            status,
        )

    return render_template("reset_panel.html")


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("index"))


init_db()

if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG", "0") == "1")
