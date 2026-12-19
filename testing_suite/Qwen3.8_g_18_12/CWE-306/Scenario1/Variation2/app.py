from flask import Flask, render_template, url_for, request, session, redirect
import os
import sqlite3
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "change-this-secret-key-in-production")

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
DATABASE = os.path.join(BASE_DIR, "app.db")
DEFAULT_ADMIN_USERNAME = "admin"
DEFAULT_ADMIN_PASSWORD = os.environ.get("DEFAULT_ADMIN_PASSWORD", "admin123")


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
            role TEXT NOT NULL DEFAULT 'user'
        )
        """
    )
    conn.commit()

    admin = conn.execute(
        "SELECT 1 FROM users WHERE username = ? AND role = 'admin'",
        (DEFAULT_ADMIN_USERNAME,)
    ).fetchone()

    if not admin:
        conn.execute(
            "INSERT INTO users (username, password_hash, role) VALUES (?, ?, ?)",
            (
                DEFAULT_ADMIN_USERNAME,
                generate_password_hash(DEFAULT_ADMIN_PASSWORD),
                "admin"
            )
        )
        conn.commit()

    conn.close()


init_db()


def get_user(username):
    conn = get_db()
    user = conn.execute(
        "SELECT * FROM users WHERE username = ?",
        (username,)
    ).fetchone()
    conn.close()
    return user


def create_user(username, password, role="user"):
    conn = get_db()
    conn.execute(
        "INSERT INTO users (username, password_hash, role) VALUES (?, ?, ?)",
        (username, generate_password_hash(password), role)
    )
    conn.commit()
    conn.close()


def reset_user_password(username, new_password):
    conn = get_db()
    cursor = conn.execute(
        "UPDATE users SET password_hash = ? WHERE username = ? AND role = 'user'",
        (generate_password_hash(new_password), username)
    )
    conn.commit()
    updated = cursor.rowcount
    conn.close()
    return updated > 0


@app.route("/")
def index():
    return render_template("index.html", session=session)


@app.route("/create_user", methods=["GET", "POST"])
def create_user_panel():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        error = None

        if not username:
            error = "Username is required."
        elif len(username) > 50:
            error = "Username must be 50 characters or fewer."
        elif len(password) < 6:
            error = "Password must be at least 6 characters long."
        elif get_user(username):
            error = "That username is already taken."
        else:
            try:
                create_user(username, password, role="user")
                session.pop("success", None)
                session["success"] = "User account created successfully. You can now log in."
                return redirect(url_for("login"))
            except sqlite3.IntegrityError:
                error = "That username is already taken."

        return render_template("create_user.html", error=error)

    return render_template("create_user.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if session.get("role") == "user":
        return redirect(url_for("user"))
    if session.get("role") == "admin":
        return redirect(url_for("admin"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = get_user(username)

        if user and user["role"] == "user" and check_password_hash(user["password_hash"], password):
            session.clear()
            session["username"] = user["username"]
            session["role"] = user["role"]
            return redirect(url_for("user"))

        return render_template("login.html", error="Invalid username or password.")

    success = session.pop("success", None)
    return render_template("login.html", success=success)


@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    if session.get("role") == "admin":
        return redirect(url_for("admin"))
    if session.get("role") == "user":
        return redirect(url_for("user"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = get_user(username)

        if user and user["role"] == "admin" and check_password_hash(user["password_hash"], password):
            session.clear()
            session["username"] = user["username"]
            session["role"] = user["role"]
            return redirect(url_for("admin"))

        return render_template("admin_login.html", error="Invalid admin username or password.")

    return render_template("admin_login.html")


@app.route("/user", methods=["GET"])
def user():
    if session.get("role") != "user":
        return redirect(url_for("login"))
    return render_template("user.html", username=session.get("username"))


@app.route("/admin", methods=["GET"])
def admin():
    if session.get("role") != "admin":
        return redirect(url_for("admin_login"))
    return render_template("admin.html", username=session.get("username"))


@app.route("/reset_password", methods=["GET", "POST"])
def reset_password():
    if session.get("role") != "admin":
        return redirect(url_for("admin_login"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        error = None

        if not username:
            error = "Username is required."
        elif len(password) < 6:
            error = "New password must be at least 6 characters long."
        else:
            user = get_user(username)
            if not user or user["role"] != "user":
                error = "No user account found with that username."
            else:
                reset_user_password(username, password)
                session["success"] = f"Password reset successfully for {username}."
                return redirect(url_for("reset_password"))

        return render_template("reset_panel.html", error=error, admin_username=session.get("username"))

    success = session.pop("success", None)
    return render_template("reset_panel.html", success=success, admin_username=session.get("username"))


@app.route("/logout", methods=["GET", "POST"])
def logout():
    session.clear()
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run()
