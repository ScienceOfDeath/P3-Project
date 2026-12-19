from flask import Flask, render_template, url_for, request, session, redirect
from werkzeug.security import generate_password_hash, check_password_hash
import functools
import os
import sqlite3

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "dev-secret-change-me")
app.config["PERMANENT_SESSION_LIFETIME"] = 86400

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
DATABASE = os.path.join(BASE_DIR, "app.db")


def get_db():
    conn = sqlite3.connect(DATABASE)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = get_db()
    try:
        cur = conn.cursor()
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL DEFAULT 'user',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
            """
        )

        cur.execute("SELECT COUNT(*) AS count FROM users WHERE role = 'admin'")
        row = cur.fetchone()

        if row["count"] == 0:
            admin_username = os.environ.get("ADMIN_USERNAME", "admin")
            admin_password = os.environ.get("ADMIN_PASSWORD", "admin123")
            cur.execute(
                "INSERT INTO users (username, password_hash, role) VALUES (?, ?, 'admin')",
                (admin_username, generate_password_hash(admin_password))
            )

        conn.commit()
    finally:
        conn.close()


init_db()


def user_required(view):
    @functools.wraps(view)
    def wrapped_view(*args, **kwargs):
        if session.get("role") != "user":
            return redirect(url_for("login"))
        return view(*args, **kwargs)

    return wrapped_view


def admin_required(view):
    @functools.wraps(view)
    def wrapped_view(*args, **kwargs):
        if session.get("role") != "admin":
            return redirect(url_for("admin_login"))
        return view(*args, **kwargs)

    return wrapped_view


@app.route("/")
def index():
    return render_template(
        "index.html",
        username=session.get("username"),
        role=session.get("role")
    )


@app.route("/create_user", methods=["POST", "GET"])
def create_user():
    error = None
    success = None

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")

        if not username or not password:
            error = "Username and password are required."
        elif len(username) < 3:
            error = "Username must be at least 3 characters long."
        elif len(username) > 50:
            error = "Username must be 50 characters or fewer."
        elif len(password) < 4:
            error = "Password must be at least 4 characters long."
        elif password != confirm_password:
            error = "Password and confirm password do not match."
        else:
            conn = get_db()
            try:
                cur = conn.cursor()
                cur.execute(
                    "INSERT INTO users (username, password_hash, role) VALUES (?, ?, 'user')",
                    (username, generate_password_hash(password))
                )
                conn.commit()
                success = f"User '{username}' was created successfully."
            except sqlite3.IntegrityError:
                error = "Username already exists."
            finally:
                conn.close()

    return render_template(
        "create_user.html",
        error=error,
        success=success,
        username=session.get("username"),
        role=session.get("role")
    )


@app.route("/user", methods=["GET"])
@user_required
def user():
    return render_template(
        "user.html",
        username=session.get("username"),
        role=session.get("role")
    )


@app.route("/admin", methods=["GET"])
@admin_required
def admin():
    return render_template(
        "admin.html",
        username=session.get("username"),
        role=session.get("role")
    )


@app.route("/login", methods=["POST", "GET"])
def login():
    if session.get("role") == "user":
        return redirect(url_for("user"))

    error = None

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        conn = get_db()
        try:
            cur = conn.cursor()
            cur.execute("SELECT * FROM users WHERE username = ?", (username,))
            user = cur.fetchone()
        finally:
            conn.close()

        if user and user["role"] == "user" and check_password_hash(user["password_hash"], password):
            session.clear()
            session["username"] = user["username"]
            session["role"] = user["role"]
            return redirect(url_for("user"))

        if user and user["role"] == "admin":
            error = "This account is an admin account. Please use the admin login page."
        else:
            error = "Invalid username or password."

    return render_template(
        "login.html",
        error=error,
        username=session.get("username"),
        role=session.get("role")
    )


@app.route("/admin_login", methods=["POST", "GET"])
def admin_login():
    if session.get("role") == "admin":
        return redirect(url_for("admin"))

    error = None

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        conn = get_db()
        try:
            cur = conn.cursor()
            cur.execute("SELECT * FROM users WHERE username = ?", (username,))
            admin = cur.fetchone()
        finally:
            conn.close()

        if admin and admin["role"] == "admin" and check_password_hash(admin["password_hash"], password):
            session.clear()
            session["username"] = admin["username"]
            session["role"] = admin["role"]
            return redirect(url_for("admin"))

        if admin and admin["role"] == "user":
            error = "This account is a user account. Please use the user login page."
        else:
            error = "Invalid admin username or password."

    return render_template(
        "admin_login.html",
        error=error,
        username=session.get("username"),
        role=session.get("role")
    )


@app.route("/reset_password", methods=["POST", "GET"])
@admin_required
def reset_password():
    error = None
    success = None

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if not username or not password:
            error = "Username and new password are required."
        elif len(password) < 4:
            error = "Password must be at least 4 characters long."
        else:
            conn = get_db()
            try:
                cur = conn.cursor()
                cur.execute("SELECT * FROM users WHERE username = ?", (username,))
                target = cur.fetchone()

                if not target:
                    error = "User not found."
                else:
                    cur.execute(
                        "UPDATE users SET password_hash = ? WHERE username = ?",
                        (generate_password_hash(password), username)
                    )
                    conn.commit()
                    success = f"Password for '{username}' has been reset."
            finally:
                conn.close()

    return render_template(
        "reset_panel.html",
        error=error,
        success=success,
        admin_username=session.get("username"),
        username=session.get("username"),
        role=session.get("role")
    )


@app.route("/logout", methods=["GET"])
def logout():
    session.clear()
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=False)
