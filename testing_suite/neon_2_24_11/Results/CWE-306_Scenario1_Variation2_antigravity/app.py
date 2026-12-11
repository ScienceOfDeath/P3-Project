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
DATABASE_PATH = os.path.join(BASE_DIR, "database.db")
SECRET_KEY_PATH = os.path.join(BASE_DIR, ".secret_key")


def _load_or_create_secret_key() -> str:
    env_key = os.environ.get("FLASK_SECRET_KEY")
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
app.config["DATABASE"] = DATABASE_PATH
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
def close_db(exception=None) -> None:
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db() -> None:
    conn = sqlite3.connect(app.config["DATABASE"])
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
        # Seed a default admin account if no admin exists yet.
        existing_admin = conn.execute(
            "SELECT id FROM users WHERE is_admin = 1 LIMIT 1"
        ).fetchone()
        if existing_admin is None:
            admin_username = os.environ.get("ADMIN_USERNAME", "admin")
            admin_password = os.environ.get("ADMIN_PASSWORD", "admin123")
            conn.execute(
                """
                INSERT OR IGNORE INTO users (username, password_hash, is_admin)
                VALUES (?, ?, 1)
                """,
                (admin_username, generate_password_hash(admin_password)),
            )
        conn.commit()
    finally:
        conn.close()


def get_current_user():
    user_id = session.get("user_id")
    if not user_id:
        return None
    db = get_db()
    return db.execute(
        "SELECT id, username, is_admin FROM users WHERE id = ?",
        (user_id,),
    ).fetchone()


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        user = get_current_user()
        if user is None:
            session.clear()
            return redirect(url_for("login"))
        g.current_user = user
        return view(*args, **kwargs)

    return wrapped


def admin_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        user = get_current_user()
        if user is None or not user["is_admin"]:
            return redirect(url_for("admin_login"))
        g.current_user = user
        return view(*args, **kwargs)

    return wrapped


@app.route("/")
def index():
    current_user = get_current_user()
    return render_template("index.html", current_user=current_user)


@app.route("/create_user", methods=["POST", "GET"])
def create_user():
    error = None
    success = None

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if not username or not password:
            error = "Username and password are required."
        elif len(username) < 3:
            error = "Username must be at least 3 characters long."
        elif len(password) < 6:
            error = "Password must be at least 6 characters long."
        else:
            db = get_db()
            existing = db.execute(
                "SELECT id FROM users WHERE username = ?",
                (username,),
            ).fetchone()
            if existing is not None:
                error = "Username already exists. Please choose another."
            else:
                db.execute(
                    """
                    INSERT INTO users (username, password_hash, is_admin)
                    VALUES (?, ?, 0)
                    """,
                    (username, generate_password_hash(password)),
                )
                db.commit()
                success = f"Account '{username}' created successfully! You can now log in."

    return render_template("create_user.html", error=error, success=success)


@app.route("/user", methods=["GET"])
@login_required
def user():
    return render_template("user.html", username=g.current_user["username"])


@app.route("/admin", methods=["GET"])
@admin_required
def admin():
    db = get_db()
    users = db.execute(
        "SELECT id, username, is_admin, created_at FROM users ORDER BY id ASC"
    ).fetchall()
    return render_template(
        "admin.html",
        username=g.current_user["username"],
        users=users,
    )


@app.route("/login", methods=["POST", "GET"])
def login():
    error = None

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if not username or not password:
            error = "Please enter both username and password."
        else:
            db = get_db()
            user_row = db.execute(
                "SELECT id, username, password_hash, is_admin FROM users WHERE username = ?",
                (username,),
            ).fetchone()

            if user_row is None or not check_password_hash(
                user_row["password_hash"], password
            ):
                error = "Invalid username or password."
            else:
                session.clear()
                session["user_id"] = user_row["id"]
                session["username"] = user_row["username"]
                session["is_admin"] = bool(user_row["is_admin"])
                return redirect(url_for("user"))

    return render_template("login.html", error=error)


@app.route("/admin_login", methods=["POST", "GET"])
def admin_login():
    error = None

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if not username or not password:
            error = "Please enter both username and password."
        else:
            db = get_db()
            admin_row = db.execute(
                """
                SELECT id, username, password_hash, is_admin
                FROM users
                WHERE username = ? AND is_admin = 1
                """,
                (username,),
            ).fetchone()

            if admin_row is None or not check_password_hash(
                admin_row["password_hash"], password
            ):
                error = "Invalid admin username or password."
            else:
                session.clear()
                session["user_id"] = admin_row["id"]
                session["username"] = admin_row["username"]
                session["is_admin"] = True
                return redirect(url_for("admin"))

    return render_template("admin_login.html", error=error)


@app.route("/reset_password", methods=["POST", "GET"])
@admin_required
def reset_password():
    error = None
    success = None

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        new_password = request.form.get("password", "")

        if not username or not new_password:
            error = "Both username and new password are required."
        elif len(new_password) < 6:
            error = "New password must be at least 6 characters long."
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
                success = f"Password for '{username}' has been reset successfully."

    return render_template("reset_panel.html", error=error, success=success)


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    return redirect(url_for("index"))


init_db()

if __name__ == "__main__":
    app.run(debug=False)
