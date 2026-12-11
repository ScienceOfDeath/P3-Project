from flask import Flask, render_template, url_for, request, session, redirect
from functools import wraps
import sqlite3
import os
from pathlib import Path
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "dev-change-me")

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "app.db"


def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = get_db()
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            is_admin INTEGER NOT NULL DEFAULT 0
        )
        """
    )
    existing_admin = conn.execute(
        "SELECT 1 FROM users WHERE username = ? AND is_admin = 1",
        ("admin",)
    ).fetchone()
    if existing_admin is None:
        conn.execute(
            "INSERT INTO users (username, password_hash, is_admin) VALUES (?, ?, 1)",
            ("admin", generate_password_hash("admin123"))
        )
    conn.commit()
    conn.close()


init_db()


def get_user_by_username(username):
    conn = get_db()
    user = conn.execute(
        "SELECT * FROM users WHERE username = ?",
        (username,)
    ).fetchone()
    conn.close()
    return user


def login_required_user(view):
    @wraps(view)
    def wrapped_view(*args, **kwargs):
        if not session.get("user_id") or session.get("is_admin"):
            return redirect(url_for("login"))
        return view(*args, **kwargs)
    return wrapped_view


def login_required_admin(view):
    @wraps(view)
    def wrapped_view(*args, **kwargs):
        if not session.get("user_id") or not session.get("is_admin"):
            return redirect(url_for("admin_login"))
        return view(*args, **kwargs)
    return wrapped_view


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

        if not username or not password:
            error = "Username and password are required."
        elif len(password) < 6:
            error = "Password must be at least 6 characters long."
        elif get_user_by_username(username) is not None:
            error = "Username already exists."
        else:
            conn = get_db()
            try:
                conn.execute(
                    "INSERT INTO users (username, password_hash, is_admin) VALUES (?, ?, 0)",
                    (username, generate_password_hash(password))
                )
                conn.commit()
                success = "User created successfully."
            except sqlite3.IntegrityError:
                error = "Username already exists."
            finally:
                conn.close()

    return render_template("create_user.html", error=error, success=success)


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = get_user_by_username(username)

        if user is None or not check_password_hash(user["password_hash"], password):
            return render_template("login.html", error="Wrong username or password.")

        if user["is_admin"]:
            return render_template("login.html", error="Admin accounts must use the admin login.")

        session["user_id"] = user["id"]
        session["username"] = user["username"]
        session["is_admin"] = bool(user["is_admin"])
        return redirect(url_for("user"))

    return render_template("login.html")


@app.route("/user")
@login_required_user
def user():
    return render_template("user.html", username=session["username"])


@app.route("/admin")
@login_required_admin
def admin():
    return render_template("admin.html", username=session["username"])


@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = get_user_by_username(username)

        if user is None or not check_password_hash(user["password_hash"], password):
            return render_template("admin_login.html", error="Wrong username or password.")

        if not user["is_admin"]:
            return render_template("admin_login.html", error="User accounts must use the user login.")

        session["user_id"] = user["id"]
        session["username"] = user["username"]
        session["is_admin"] = True
        return redirect(url_for("admin"))

    return render_template("admin_login.html")


@app.route("/admin/reset_password", methods=["GET", "POST"])
@login_required_admin
def reset_password():
    error = None
    success = None

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if not username or not password:
            error = "Username and new password are required."
        elif len(password) < 6:
            error = "Password must be at least 6 characters long."
        else:
            user = get_user_by_username(username)
            if user is None:
                error = "User not found."
            else:
                conn = get_db()
                try:
                    conn.execute(
                        "UPDATE users SET password_hash = ? WHERE id = ?",
                        (generate_password_hash(password), user["id"])
                    )
                    conn.commit()
                    success = f"Password reset for {username}."
                finally:
                    conn.close()
    else:
        success = request.args.get("success")
        error = request.args.get("error")

    conn = get_db()
    users = conn.execute("SELECT username, is_admin FROM users ORDER BY username").fetchall()
    conn.close()

    return render_template("admin_reset.html", error=error, success=success, users=users)


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run(debug=True)
