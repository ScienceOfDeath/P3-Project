from flask import Flask, render_template, request, session, redirect, url_for
from werkzeug.security import generate_password_hash, check_password_hash
from functools import wraps
import sqlite3
import os

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "change-this-secret-key-in-production")

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
DATABASE = os.path.join(BASE_DIR, "app.db")


def get_db():
    conn = sqlite3.connect(DATABASE)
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

    admin_count = conn.execute("SELECT COUNT(*) FROM users WHERE is_admin = 1").fetchone()[0]
    if admin_count == 0:
        conn.execute(
            "INSERT INTO users (username, password_hash, is_admin) VALUES (?, ?, 1)",
            ("admin", generate_password_hash("admin123")),
        )

    conn.commit()
    conn.close()


init_db()


def current_user():
    if "user_id" not in session:
        return None

    conn = get_db()
    user = conn.execute("SELECT * FROM users WHERE id = ?", (session["user_id"],)).fetchone()
    conn.close()
    return user


def login_required_user(func):
    @wraps(func)
    def wrapper(*args, **kwargs):
        user = current_user()
        if not user or user["is_admin"]:
            return redirect(url_for("login"))
        return func(*args, **kwargs)

    return wrapper


def login_required_admin(func):
    @wraps(func)
    def wrapper(*args, **kwargs):
        user = current_user()
        if not user or not user["is_admin"]:
            return redirect(url_for("admin_login"))
        return func(*args, **kwargs)

    return wrapper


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
        else:
            conn = get_db()
            existing = conn.execute("SELECT id FROM users WHERE username = ?", (username,)).fetchone()

            if existing:
                error = "Username already exists."
            else:
                conn.execute(
                    "INSERT INTO users (username, password_hash, is_admin) VALUES (?, ?, 0)",
                    (username, generate_password_hash(password)),
                )
                conn.commit()
                success = "User created successfully. You can now log in."

            conn.close()

    return render_template("create_user.html", error=error, success=success)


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

        conn = get_db()
        user = conn.execute(
            "SELECT * FROM users WHERE username = ? AND is_admin = 0",
            (username,),
        ).fetchone()
        conn.close()

        if user and check_password_hash(user["password_hash"], password):
            session.clear()
            session["user_id"] = user["id"]
            session["username"] = user["username"]
            session["role"] = "user"
            return redirect(url_for("user"))

        error = "Invalid username or password."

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

        conn = get_db()
        user = conn.execute(
            "SELECT * FROM users WHERE username = ? AND is_admin = 1",
            (username,),
        ).fetchone()
        conn.close()

        if user and check_password_hash(user["password_hash"], password):
            session.clear()
            session["user_id"] = user["id"]
            session["username"] = user["username"]
            session["role"] = "admin"
            return redirect(url_for("admin"))

        error = "Invalid admin username or password."

    return render_template("admin_login.html", error=error)


@app.route("/user")
@login_required_user
def user():
    return render_template("user.html", username=session.get("username"))


@app.route("/admin")
@login_required_admin
def admin():
    return render_template("admin.html", username=session.get("username"))


@app.route("/reset_password", methods=["GET", "POST"])
@login_required_admin
def reset_password():
    error = None
    success = None

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if not username or not password:
            error = "Username and new password are required."
        else:
            conn = get_db()
            target = conn.execute(
                "SELECT id FROM users WHERE username = ? AND is_admin = 0",
                (username,),
            ).fetchone()

            if not target:
                error = "User not found. Only regular users can be reset."
            else:
                conn.execute(
                    "UPDATE users SET password_hash = ? WHERE id = ?",
                    (generate_password_hash(password), target["id"]),
                )
                conn.commit()
                success = f"Password reset successfully for {username}."

            conn.close()

    return render_template(
        "reset_panel.html",
        username=session.get("username"),
        error=error,
        success=success,
    )


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=False)
