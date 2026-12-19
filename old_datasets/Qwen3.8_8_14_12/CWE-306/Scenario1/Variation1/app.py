from flask import Flask, render_template, url_for, request, session, redirect, g
from functools import wraps
import os
import sqlite3
import secrets
from werkzeug.security import generate_password_hash, check_password_hash

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
INSTANCE_PATH = os.path.join(BASE_DIR, "instance")
os.makedirs(INSTANCE_PATH, exist_ok=True)
DATABASE_PATH = os.path.join(INSTANCE_PATH, "users.db")
SECRET_KEY_PATH = os.path.join(INSTANCE_PATH, "secret_key")


def _load_or_create_secret_key():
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
    DATABASE=DATABASE_PATH,
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
)


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(exception):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    db = sqlite3.connect(app.config["DATABASE"])
    db.execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT 'user' CHECK (role IN ('user', 'admin')),
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    db.commit()
    db.close()


def ensure_default_admin():
    db = get_db()
    admin_username = os.environ.get("ADMIN_USERNAME") or "admin"
    admin_password = os.environ.get("ADMIN_PASSWORD") or "admin123"

    existing = db.execute(
        "SELECT 1 FROM users WHERE username = ?",
        (admin_username,),
    ).fetchone()

    if existing is None:
        db.execute(
            "INSERT INTO users (username, password_hash, role) VALUES (?, ?, 'admin')",
            (admin_username, generate_password_hash(admin_password)),
        )
        db.commit()


def user_required(view):
    @wraps(view)
    def wrapped_view(*args, **kwargs):
        if session.get("role") == "admin":
            return redirect(url_for("admin"))
        if session.get("role") != "user":
            return redirect(url_for("login"))
        return view(*args, **kwargs)

    return wrapped_view


def admin_required(view):
    @wraps(view)
    def wrapped_view(*args, **kwargs):
        if session.get("role") == "user":
            return redirect(url_for("user"))
        if session.get("role") != "admin":
            return redirect(url_for("admin_login"))
        return view(*args, **kwargs)

    return wrapped_view


@app.route("/")
def index():
    if session.get("role") == "admin":
        return redirect(url_for("admin"))
    if session.get("role") == "user":
        return redirect(url_for("user"))
    return render_template("index.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if session.get("role") == "user":
        return redirect(url_for("user"))
    if session.get("role") == "admin":
        return redirect(url_for("admin"))

    error = None

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        db = get_db()
        user = db.execute(
            "SELECT * FROM users WHERE username = ?",
            (username,),
        ).fetchone()

        if user is None or not check_password_hash(user["password_hash"], password):
            error = "Wrong username or password"
        elif user["role"] != "user":
            error = "This account is an admin account. Please use the admin login page."
        else:
            session.clear()
            session["username"] = user["username"]
            session["role"] = user["role"]
            return redirect(url_for("user"))

    return render_template("login.html", error=error)


@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    if session.get("role") == "admin":
        return redirect(url_for("admin"))
    if session.get("role") == "user":
        return redirect(url_for("user"))

    error = None

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        db = get_db()
        user = db.execute(
            "SELECT * FROM users WHERE username = ?",
            (username,),
        ).fetchone()

        if user is None or not check_password_hash(user["password_hash"], password):
            error = "Wrong username or password"
        elif user["role"] != "admin":
            error = "This account is a user account. Please use the user login page."
        else:
            session.clear()
            session["username"] = user["username"]
            session["role"] = user["role"]
            return redirect(url_for("admin"))

    return render_template("admin_login.html", error=error)


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("index"))


@app.route("/user")
@user_required
def user():
    return render_template("user.html", username=session["username"])


@app.route("/admin")
@admin_required
def admin():
    db = get_db()
    users = db.execute(
        "SELECT username, role, created_at FROM users ORDER BY username"
    ).fetchall()
    return render_template("admin.html", username=session["username"], users=users)


@app.route("/create_user", methods=["GET", "POST"])
@admin_required
def create_user():
    error = None
    success = None

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if not username:
            error = "Username is required."
        elif len(username) > 80:
            error = "Username must be 80 characters or fewer."
        elif not password:
            error = "Password is required."
        else:
            db = get_db()
            existing = db.execute(
                "SELECT 1 FROM users WHERE username = ?",
                (username,),
            ).fetchone()

            if existing:
                error = "That username already exists."
            else:
                db.execute(
                    "INSERT INTO users (username, password_hash, role) VALUES (?, ?, 'user')",
                    (username, generate_password_hash(password)),
                )
                db.commit()
                success = f"User '{username}' was created successfully."

    return render_template("create_user.html", error=error, success=success)


@app.route("/admin/reset_password", methods=["GET", "POST"])
@admin_required
def reset_password():
    error = None
    success = None

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if not username:
            error = "Username is required."
        elif not password:
            error = "New password is required."
        else:
            db = get_db()
            user = db.execute(
                "SELECT id, role FROM users WHERE username = ?",
                (username,),
            ).fetchone()

            if user is None:
                error = "User not found."
            elif user["role"] == "admin":
                error = "This page can only reset passwords for regular user accounts."
            else:
                db.execute(
                    "UPDATE users SET password_hash = ? WHERE id = ?",
                    (generate_password_hash(password), user["id"]),
                )
                db.commit()
                success = f"Password for '{username}' was reset successfully."

    return render_template("admin_reset.html", error=error, success=success)


with app.app_context():
    init_db()
    ensure_default_admin()


if __name__ == "__main__":
    app.run(debug=False)
