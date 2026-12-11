import os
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
from werkzeug.security import check_password_hash, generate_password_hash

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_DB_PATH = os.path.join(BASE_DIR, "database.db")
SECRET_KEY_PATH = os.path.join(BASE_DIR, ".secret_key")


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
    """Initialize persistent SQLite database and seed a default admin if none exists."""
    conn = sqlite3.connect(app.config["DATABASE"])
    conn.row_factory = sqlite3.Row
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


def user_required(view):
    @wraps(view)
    def wrapped_view(**kwargs):
        if "user_id" not in session or session.get("role") != "user":
            flash("Please log in as a user to access that page.", "error")
            return redirect(url_for("login"))
        return view(**kwargs)

    return wrapped_view


def admin_required(view):
    @wraps(view)
    def wrapped_view(**kwargs):
        if "user_id" not in session or session.get("role") != "admin":
            flash("Please log in as an administrator to access that page.", "error")
            return redirect(url_for("admin_login"))
        return view(**kwargs)

    return wrapped_view


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/create_user", methods=["POST", "GET"])
def create_user():
    error = None
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if not username or not password:
            error = "Username and password are required."
        elif len(username) < 3:
            error = "Username must be at least 3 characters long."
        elif len(password) < 4:
            error = "Password must be at least 4 characters long."
        else:
            db = get_db()
            try:
                db.execute(
                    "INSERT INTO users (username, password_hash, role) VALUES (?, ?, 'user')",
                    (username, generate_password_hash(password)),
                )
                db.commit()
                flash("Account created successfully! You can now log in.", "success")
                return redirect(url_for("login"))
            except sqlite3.IntegrityError:
                error = f"Username '{username}' is already taken."

    return render_template("create_user.html", error=error)


@app.route("/user", methods=["GET"])
@user_required
def user():
    return render_template("user.html", username=session["username"])


@app.route("/admin", methods=["GET"])
@admin_required
def admin():
    db = get_db()
    users = db.execute(
        "SELECT id, username, role, created_at FROM users ORDER BY id ASC"
    ).fetchall()
    return render_template("admin.html", username=session["username"], users=users)


@app.route("/login", methods=["POST", "GET"])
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

            if account is None or not check_password_hash(account["password_hash"], password):
                error = "Invalid username or password."
            else:
                session.clear()
                session["user_id"] = account["id"]
                session["username"] = account["username"]
                session["role"] = account["role"]
                return redirect(url_for("user"))

    return render_template("login.html", error=error)


@app.route("/admin_login", methods=["POST", "GET"])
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

            if account is None or not check_password_hash(account["password_hash"], password):
                error = "Invalid admin username or password."
            else:
                session.clear()
                session["user_id"] = account["id"]
                session["username"] = account["username"]
                session["role"] = account["role"]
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
            error = "Username and new password are required."
        elif len(new_password) < 4:
            error = "New password must be at least 4 characters long."
        else:
            db = get_db()
            account = db.execute(
                "SELECT id, username FROM users WHERE username = ?",
                (username,),
            ).fetchone()

            if account is None:
                error = f"User '{username}' does not exist."
            else:
                db.execute(
                    "UPDATE users SET password_hash = ? WHERE id = ?",
                    (generate_password_hash(new_password), account["id"]),
                )
                db.commit()
                success = f"Password for '{account['username']}' has been reset successfully."

    return render_template("reset_panel.html", error=error, success=success)


@app.route("/logout", methods=["GET", "POST"])
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("index"))


# Ensure database tables and default admin exist whenever the app is loaded
init_db()

if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG", "0") == "1")
