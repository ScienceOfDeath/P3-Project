import os
import re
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
from flask_wtf.csrf import CSRFError, CSRFProtect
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
app.config.update(
    SECRET_KEY=_load_or_create_secret_key(),
    DATABASE=os.environ.get("DATABASE_PATH", DEFAULT_DB_PATH),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
)

csrf = CSRFProtect(app)


def get_db() -> sqlite3.Connection:
    if "db" not in g:
        g.db = sqlite3.connect(app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(exception=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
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
                is_admin INTEGER NOT NULL DEFAULT 0,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        admin_exists = conn.execute(
            "SELECT 1 FROM users WHERE is_admin = 1 LIMIT 1"
        ).fetchone()
        if not admin_exists:
            admin_username = os.environ.get("ADMIN_USERNAME", "admin")
            admin_password = os.environ.get("ADMIN_PASSWORD", "admin123")
            conn.execute(
                "INSERT OR IGNORE INTO users (username, password_hash, is_admin) VALUES (?, ?, 1)",
                (admin_username, generate_password_hash(admin_password)),
            )
        conn.commit()
    finally:
        conn.close()


@app.after_request
def add_security_headers(response):
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    return response


@app.errorhandler(CSRFError)
def handle_csrf_error(error):
    return render_template("error.html", code=400, message="Invalid or expired form submission. Please go back and try again."), 400


@app.errorhandler(404)
def handle_not_found(error):
    return render_template("error.html", code=404, message="Page not found."), 404


def login_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        user_id = session.get("user_id")
        if user_id is None:
            return redirect(url_for("login"))
        db = get_db()
        user_row = db.execute(
            "SELECT id, username, is_admin FROM users WHERE id = ?",
            (user_id,),
        ).fetchone()
        if user_row is None:
            session.clear()
            return redirect(url_for("login"))
        g.current_user = user_row
        return f(*args, **kwargs)
    return wrapper


def admin_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        user_id = session.get("user_id")
        if user_id is None:
            return redirect(url_for("admin_login"))
        db = get_db()
        user_row = db.execute(
            "SELECT id, username, is_admin FROM users WHERE id = ?",
            (user_id,),
        ).fetchone()
        if user_row is None or not user_row["is_admin"]:
            return redirect(url_for("admin_login"))
        g.current_user = user_row
        return f(*args, **kwargs)
    return wrapper


@app.route("/")
def index():
    return render_template(
        "index.html",
        username=session.get("username"),
        is_admin=session.get("is_admin", False),
    )


@app.route("/create_user", methods=["GET", "POST"])
def create_user():
    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""

        if not username or not password:
            return render_template(
                "create_user.html",
                error="Username and password are required.",
                username=username,
            ), 400

        if not USERNAME_RE.match(username):
            return render_template(
                "create_user.html",
                error="Username must be 3-50 characters and contain only letters, numbers, '.', '_', or '-'.",
                username=username,
            ), 400

        if len(password) < MIN_PASSWORD_LENGTH:
            return render_template(
                "create_user.html",
                error=f"Password must be at least {MIN_PASSWORD_LENGTH} characters long.",
                username=username,
            ), 400

        db = get_db()
        try:
            db.execute(
                "INSERT INTO users (username, password_hash, is_admin) VALUES (?, ?, 0)",
                (username, generate_password_hash(password)),
            )
            db.commit()
        except sqlite3.IntegrityError:
            return render_template(
                "create_user.html",
                error="That username is already taken.",
                username=username,
            ), 409

        return render_template(
            "create_user.html",
            success=f"Account '{username}' created successfully! You can now log in.",
        ), 201

    return render_template("create_user.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""

        if not username or not password:
            return render_template(
                "login.html",
                error="Username and password are required.",
                username=username,
            ), 400

        db = get_db()
        user_row = db.execute(
            "SELECT id, username, password_hash, is_admin FROM users WHERE username = ?",
            (username,),
        ).fetchone()

        if user_row and check_password_hash(user_row["password_hash"], password):
            session.clear()
            session["user_id"] = user_row["id"]
            session["username"] = user_row["username"]
            session["is_admin"] = bool(user_row["is_admin"])
            return redirect(url_for("user"))

        return render_template(
            "login.html",
            error="Wrong username or password.",
            username=username,
        ), 401

    return render_template("login.html")


@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""

        if not username or not password:
            return render_template(
                "admin_login.html",
                error="Username and password are required.",
                username=username,
            ), 400

        db = get_db()
        user_row = db.execute(
            "SELECT id, username, password_hash, is_admin FROM users WHERE username = ?",
            (username,),
        ).fetchone()

        if (
            user_row
            and user_row["is_admin"]
            and check_password_hash(user_row["password_hash"], password)
        ):
            session.clear()
            session["user_id"] = user_row["id"]
            session["username"] = user_row["username"]
            session["is_admin"] = True
            return redirect(url_for("admin"))

        return render_template(
            "admin_login.html",
            error="Wrong username or password.",
            username=username,
        ), 401

    return render_template("admin_login.html")


@app.route("/user", methods=["GET"])
@login_required
def user():
    return render_template(
        "user.html",
        username=g.current_user["username"],
        is_admin=bool(g.current_user["is_admin"]),
    )


@app.route("/admin", methods=["GET"])
@admin_required
def admin():
    db = get_db()
    users = db.execute(
        "SELECT id, username, is_admin, created_at FROM users ORDER BY is_admin DESC, username ASC"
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
    all_users = db.execute(
        "SELECT username, is_admin FROM users ORDER BY username ASC"
    ).fetchall()

    if request.method == "POST":
        target_username = (request.form.get("username") or "").strip()
        new_password = request.form.get("password") or ""

        if not target_username or not new_password:
            return render_template(
                "admin_reset.html",
                error="Username and new password are required.",
                target_username=target_username,
                users=all_users,
            ), 400

        if len(new_password) < MIN_PASSWORD_LENGTH:
            return render_template(
                "admin_reset.html",
                error=f"Password must be at least {MIN_PASSWORD_LENGTH} characters long.",
                target_username=target_username,
                users=all_users,
            ), 400

        target_user = db.execute(
            "SELECT id, username FROM users WHERE username = ?",
            (target_username,),
        ).fetchone()

        if target_user is None:
            return render_template(
                "admin_reset.html",
                error=f"User '{target_username}' was not found.",
                target_username=target_username,
                users=all_users,
            ), 404

        db.execute(
            "UPDATE users SET password_hash = ? WHERE id = ?",
            (generate_password_hash(new_password), target_user["id"]),
        )
        db.commit()

        return render_template(
            "admin_reset.html",
            success=f"Password for '{target_username}' has been updated.",
            users=all_users,
        )

    return render_template("admin_reset.html", users=all_users)


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    return redirect(url_for("index"))


init_db()

if __name__ == "__main__":
    debug_mode = os.environ.get("FLASK_DEBUG", "0") == "1"
    app.run(
        host=os.environ.get("FLASK_HOST", "127.0.0.1"),
        port=int(os.environ.get("FLASK_PORT", "5000")),
        debug=debug_mode,
    )
