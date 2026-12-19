import os
import sqlite3
from functools import wraps

from flask import Flask, render_template, url_for, request, session, redirect
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "dev-secret-key-change-in-production")

DATABASE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "app.db")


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
            password TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS admins (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            password TEXT NOT NULL
        )
        """
    )
    admin = conn.execute("SELECT id FROM admins LIMIT 1").fetchone()
    if admin is None:
        conn.execute(
            "INSERT INTO admins (username, password) VALUES (?, ?)",
            ("admin", generate_password_hash("admin123")),
        )
    conn.commit()
    conn.close()


init_db()


def user_login_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if session.get("role") != "user":
            return redirect(url_for("login"))
        return f(*args, **kwargs)

    return decorated


def admin_login_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if session.get("role") != "admin":
            return redirect(url_for("admin_login"))
        return f(*args, **kwargs)

    return decorated


def get_message():
    return session.pop("message", None)


@app.route("/")
def index():
    return render_template("index.html", message=get_message())


@app.route("/create_user", methods=["GET", "POST"])
def create_user():
    error = None

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if not username or not password:
            error = "Username and password are required."
        elif len(password) < 6:
            error = "Password must be at least 6 characters long."
        else:
            conn = get_db()
            existing_user = conn.execute(
                "SELECT id FROM users WHERE username = ?", (username,)
            ).fetchone()

            if existing_user:
                error = "Username already exists."
            else:
                conn.execute(
                    "INSERT INTO users (username, password) VALUES (?, ?)",
                    (username, generate_password_hash(password)),
                )
                conn.commit()
                conn.close()
                session["message"] = "User created successfully. You can now log in."
                return redirect(url_for("login"))

            conn.close()

    return render_template("create_user.html", error=error, message=get_message())


@app.route("/login", methods=["GET", "POST"])
def login():
    error = None

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        conn = get_db()
        user = conn.execute(
            "SELECT * FROM users WHERE username = ?", (username,)
        ).fetchone()
        conn.close()

        if user and check_password_hash(user["password"], password):
            session.clear()
            session["role"] = "user"
            session["username"] = user["username"]
            session["user_id"] = user["id"]
            return redirect(url_for("user"))

        error = "Invalid username or password."

    return render_template("login.html", error=error, message=get_message())


@app.route("/user", methods=["GET"])
@user_login_required
def user():
    return render_template("user.html", username=session.get("username"), message=get_message())


@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    error = None

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        conn = get_db()
        admin = conn.execute(
            "SELECT * FROM admins WHERE username = ?", (username,)
        ).fetchone()
        conn.close()

        if admin and check_password_hash(admin["password"], password):
            session.clear()
            session["role"] = "admin"
            session["username"] = admin["username"]
            session["admin_id"] = admin["id"]
            return redirect(url_for("admin"))

        error = "Invalid admin username or password."

    return render_template("admin_login.html", error=error, message=get_message())


@app.route("/admin", methods=["GET"])
@admin_login_required
def admin():
    return render_template("admin.html", username=session.get("username"), message=get_message())


@app.route("/reset_password", methods=["GET", "POST"])
@admin_login_required
def reset_password():
    error = None

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if not username or not password:
            error = "Username and new password are required."
        elif len(password) < 6:
            error = "New password must be at least 6 characters long."
        else:
            conn = get_db()
            user = conn.execute(
                "SELECT id FROM users WHERE username = ?", (username,)
            ).fetchone()

            if user:
                conn.execute(
                    "UPDATE users SET password = ? WHERE username = ?",
                    (generate_password_hash(password), username),
                )
                conn.commit()
                conn.close()
                session["message"] = f"Password for {username} was reset successfully."
                return redirect(url_for("admin"))

            conn.close()
            error = "User not found."

    return render_template("reset_panel.html", error=error, message=get_message())


@app.route("/logout", methods=["GET", "POST"])
def logout():
    session.clear()
    session["message"] = "You have been logged out."
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run()
