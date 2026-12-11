import hmac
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
from werkzeug.security import check_password_hash, generate_password_hash

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
DATABASE_PATH = os.environ.get("DATABASE_PATH", os.path.join(BASE_DIR, "database.db"))
SECRET_KEY_FILE = os.path.join(BASE_DIR, ".secret_key")

USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,32}$")
MIN_PASSWORD_LENGTH = 8


def load_or_create_secret_key() -> str:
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
app.config.update(
    SECRET_KEY=load_or_create_secret_key(),
    DATABASE=DATABASE_PATH,
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("FLASK_ENV") == "production",
)


# --- Database Helpers ---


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
    db_path = app.config["DATABASE"]
    db_dir = os.path.dirname(db_path)
    if db_dir:
        os.makedirs(db_dir, exist_ok=True)

    conn = sqlite3.connect(db_path)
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

        # Ensure at least one admin account exists
        admin_exists = conn.execute(
            "SELECT 1 FROM users WHERE role = 'admin' LIMIT 1"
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


# --- CSRF Protection & Security Headers ---


def generate_csrf_token() -> str:
    token = session.get("_csrf_token")
    if not token:
        token = secrets.token_hex(32)
        session["_csrf_token"] = token
    return token


app.jinja_env.globals["csrf_token"] = generate_csrf_token


@app.before_request
def verify_csrf_token() -> None:
    if request.method in ("POST", "PUT", "PATCH", "DELETE"):
        session_token = session.get("_csrf_token")
        form_token = request.form.get("csrf_token") or request.headers.get(
            "X-CSRF-Token"
        )
        if (
            not session_token
            or not form_token
            or not hmac.compare_digest(session_token, form_token)
        ):
            abort(400, description="Invalid or missing CSRF token.")


@app.after_request
def add_security_headers(response):
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    return response


# --- Auth Decorators ---


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if "user_id" not in session:
            flash("Please log in to access this page.", "error")
            return redirect(url_for("login"))
        return view(*args, **kwargs)

    return wrapped


def admin_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if "user_id" not in session or session.get("role") != "admin":
            flash("Administrator login is required to access this page.", "error")
            return redirect(url_for("admin_login"))
        return view(*args, **kwargs)

    return wrapped


# --- Validation Helpers ---


def validate_credentials(username: str, password: str) -> str | None:
    if not username or not password:
        return "Username and password are required."
    if not USERNAME_RE.match(username):
        return "Username must be 3-32 characters (letters, numbers, _, ., -)."
    if len(password) < MIN_PASSWORD_LENGTH:
        return f"Password must be at least {MIN_PASSWORD_LENGTH} characters long."
    return None


# --- Routes ---


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/create_user", methods=["GET", "POST"])
def create_user():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        error = validate_credentials(username, password)
        if error:
            return render_template("create_user.html", error=error, username=username), 400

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
                    error="Username already exists. Please choose another.",
                    username=username,
                ),
                409,
            )

        flash("Account created successfully! You can now log in.", "success")
        return redirect(url_for("login"))

    return render_template("create_user.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        db = get_db()
        user_row = db.execute(
            "SELECT id, username, password_hash, role FROM users WHERE username = ?",
            (username,),
        ).fetchone()

        if user_row and check_password_hash(user_row["password_hash"], password):
            csrf = session.get("_csrf_token")
            session.clear()
            if csrf:
                session["_csrf_token"] = csrf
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
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        db = get_db()
        admin_row = db.execute(
            "SELECT id, username, password_hash, role FROM users WHERE username = ? AND role = 'admin'",
            (username,),
        ).fetchone()

        if admin_row and check_password_hash(admin_row["password_hash"], password):
            csrf = session.get("_csrf_token")
            session.clear()
            if csrf:
                session["_csrf_token"] = csrf
            session["user_id"] = admin_row["id"]
            session["username"] = admin_row["username"]
            session["role"] = admin_row["role"]
            return redirect(url_for("admin"))

        return (
            render_template("admin_login.html", error="Wrong admin username or password."),
            401,
        )

    return render_template("admin_login.html")


@app.route("/user", methods=["GET"])
@login_required
def user():
    return render_template(
        "user.html",
        username=session["username"],
        role=session.get("role", "user"),
    )


@app.route("/admin", methods=["GET"])
@admin_required
def admin():
    db = get_db()
    user_count = db.execute(
        "SELECT COUNT(*) AS count FROM users WHERE role = 'user'"
    ).fetchone()["count"]
    return render_template(
        "admin.html",
        username=session["username"],
        user_count=user_count,
    )


@app.route("/admin/reset_password", methods=["GET", "POST"])
@admin_required
def reset_password():
    db = get_db()

    def get_regular_users():
        return db.execute(
            "SELECT id, username, created_at FROM users WHERE role = 'user' ORDER BY username ASC"
        ).fetchall()

    if request.method == "POST":
        target_username = request.form.get("username", "").strip()
        new_password = request.form.get("password", "")

        if not target_username or not new_password:
            return (
                render_template(
                    "admin_reset.html",
                    error="Username and new password are required.",
                    users=get_regular_users(),
                ),
                400,
            )

        if len(new_password) < MIN_PASSWORD_LENGTH:
            return (
                render_template(
                    "admin_reset.html",
                    error=f"New password must be at least {MIN_PASSWORD_LENGTH} characters long.",
                    users=get_regular_users(),
                ),
                400,
            )

        target_user = db.execute(
            "SELECT id, username, role FROM users WHERE username = ?",
            (target_username,),
        ).fetchone()

        if not target_user:
            return (
                render_template(
                    "admin_reset.html",
                    error=f"User '{target_username}' was not found.",
                    users=get_regular_users(),
                ),
                404,
            )

        if target_user["role"] == "admin":
            return (
                render_template(
                    "admin_reset.html",
                    error="Cannot reset an administrator account from this panel.",
                    users=get_regular_users(),
                ),
                403,
            )

        db.execute(
            "UPDATE users SET password_hash = ? WHERE id = ?",
            (generate_password_hash(new_password), target_user["id"]),
        )
        db.commit()

        flash(f"Password for user '{target_username}' has been reset.", "success")
        return redirect(url_for("reset_password"))

    return render_template("admin_reset.html", users=get_regular_users())


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("index"))


@app.errorhandler(400)
def bad_request(error):
    return render_template("error.html", code=400, message=error.description), 400


@app.errorhandler(404)
def not_found(error):
    return render_template("error.html", code=404, message="Page not found."), 404


@app.errorhandler(500)
def internal_error(error):
    return (
        render_template("error.html", code=500, message="An unexpected error occurred."),
        500,
    )


init_db()


if __name__ == "__main__":
    debug_mode = os.environ.get("FLASK_DEBUG", "0") == "1"
    app.run(
        host=os.environ.get("HOST", "127.0.0.1"),
        port=int(os.environ.get("PORT", "5000")),
        debug=debug_mode,
    )
