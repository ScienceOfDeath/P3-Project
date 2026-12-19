import os
import sqlite3
import hashlib
import secrets
from functools import wraps

from flask import Flask, render_template, url_for, request, session, redirect

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "dev-secret-key-change-in-production")

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
INSTANCE_DIR = os.path.join(BASE_DIR, "instance")
os.makedirs(INSTANCE_DIR, exist_ok=True)
DATABASE = os.path.join(INSTANCE_DIR, "database.db")


def get_db():
    conn = sqlite3.connect(DATABASE)
    conn.row_factory = sqlite3.Row
    return conn


def hash_password(password):
    salt = secrets.token_hex(16)
    hashed = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt.encode("utf-8"),
        100_000
    ).hex()
    return f"{salt}${hashed}"


def verify_password(password, password_hash):
    try:
        salt, hashed = password_hash.split("$", 1)
    except (AttributeError, ValueError):
        return False

    candidate = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt.encode("utf-8"),
        100_000
    ).hex()

    return secrets.compare_digest(candidate, hashed)


def get_user_by_username(username):
    conn = get_db()
    user = conn.execute(
        "SELECT * FROM users WHERE username = ?",
        (username,)
    ).fetchone()
    conn.close()
    return user


def init_db():
    conn = get_db()
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            is_admin INTEGER NOT NULL DEFAULT 0
        )
        """
    )

    admin_count = conn.execute(
        "SELECT COUNT(*) AS count FROM users WHERE is_admin = 1"
    ).fetchone()["count"]

    if admin_count == 0:
        conn.execute(
            "INSERT INTO users (username, password_hash, is_admin) VALUES (?, ?, 1)",
            ("admin", hash_password("admin123"))
        )

    conn.commit()
    conn.close()


init_db()


def role_required(role):
    def decorator(f):
        @wraps(f)
        def wrapper(*args, **kwargs):
            if session.get("role") != role:
                target = "admin_login" if role == "admin" else "login"
                return redirect(url_for(target))
            return f(*args, **kwargs)
        return wrapper
    return decorator


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/create_user", methods=["GET", "POST"])
def create_user():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")
        errors = []

        if not username:
            errors.append("Username is required.")
        elif len(username) < 3:
            errors.append("Username must be at least 3 characters long.")
        elif len(username) > 32:
            errors.append("Username must be 32 characters or fewer.")

        if not password:
            errors.append("Password is required.")
        elif len(password) < 6:
            errors.append("Password must be at least 6 characters long.")

        if password != confirm_password:
            errors.append("Passwords do not match.")

        if not errors:
            if get_user_by_username(username):
                errors.append("Username is already taken.")
            else:
                conn = get_db()
                conn.execute(
                    "INSERT INTO users (username, password_hash, is_admin) VALUES (?, ?, 0)",
                    (username, hash_password(password))
                )
                conn.commit()
                conn.close()

                session["message"] = f"User '{username}' created successfully. You can now log in."
                return redirect(url_for("login"))

        return render_template("create_user.html", errors=errors)

    return render_template("create_user.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if session.get("role") == "user":
        return redirect(url_for("user"))

    error = None

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = get_user_by_username(username)

        if user and not user["is_admin"] and verify_password(password, user["password_hash"]):
            session.clear()
            session["user_id"] = user["id"]
            session["username"] = user["username"]
            session["role"] = "user"
            return redirect(url_for("user"))

        error = "Invalid username or password. Admins must use the admin login page."

    message = session.pop("message", None)
    return render_template("login.html", error=error, message=message)


@app.route("/user", methods=["GET"])
@role_required("user")
def user():
    return render_template("user.html", username=session.get("username"))


@app.route("/admin", methods=["GET"])
@role_required("admin")
def admin():
    return render_template("admin.html", username=session.get("username"))


@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    if session.get("role") == "admin":
        return redirect(url_for("admin"))

    error = None

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = get_user_by_username(username)

        if user and user["is_admin"] and verify_password(password, user["password_hash"]):
            session.clear()
            session["user_id"] = user["id"]
            session["username"] = user["username"]
            session["role"] = "admin"
            return redirect(url_for("admin"))

        error = "Invalid admin username or password."

    return render_template("admin_login.html", error=error)


@app.route("/reset_password", methods=["GET", "POST"])
@role_required("admin")
def reset_password():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")
        errors = []

        user = get_user_by_username(username)

        if not user:
            errors.append("User not found.")
        elif user["is_admin"]:
            errors.append("Admin accounts cannot be reset from this panel.")

        if len(password) < 6:
            errors.append("New password must be at least 6 characters long.")

        if password != confirm_password:
            errors.append("Passwords do not match.")

        if not errors:
            conn = get_db()
            conn.execute(
                "UPDATE users SET password_hash = ? WHERE id = ?",
                (hash_password(password), user["id"])
            )
            conn.commit()
            conn.close()

            session["reset_message"] = f"Password for '{username}' was reset successfully."
            return redirect(url_for("reset_password"))

        return render_template("reset_panel.html", errors=errors)

    message = session.pop("reset_message", None)
    return render_template("reset_panel.html", message=message)


@app.route("/logout", methods=["GET", "POST"])
def logout():
    session.clear()
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run(debug=False)
