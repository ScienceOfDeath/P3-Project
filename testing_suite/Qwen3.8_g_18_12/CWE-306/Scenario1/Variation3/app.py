from flask import Flask, render_template, url_for, request, session, redirect
import os
import sqlite3
from functools import wraps
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "dev-secret-key-change-in-production")
app.config["DATABASE"] = os.path.join(app.root_path, "app.db")


def get_db():
    conn = sqlite3.connect(app.config["DATABASE"])
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = get_db()
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL CHECK (role IN ('user', 'admin'))
        )
        """
    )

    admin = conn.execute(
        "SELECT id FROM users WHERE username = ? AND role = 'admin'",
        ("admin",),
    ).fetchone()

    if admin is None:
        admin_password = os.environ.get("ADMIN_PASSWORD", "admin123")
        conn.execute(
            "INSERT INTO users (username, password_hash, role) VALUES (?, ?, ?)",
            ("admin", generate_password_hash(admin_password), "admin"),
        )

    conn.commit()
    conn.close()


init_db()


def get_user(username):
    conn = get_db()
    user = conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
    conn.close()
    return user


def role_required(role):
    def decorator(view):
        @wraps(view)
        def wrapper(*args, **kwargs):
            if session.get("role") != role:
                return redirect(url_for("login" if role == "user" else "admin_login"))
            return view(*args, **kwargs)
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

        if not username or not password:
            return render_template("create_user.html", error="Username and password are required.")

        if len(password) < 6:
            return render_template("create_user.html", error="Password must be at least 6 characters long.")

        conn = get_db()
        existing = conn.execute("SELECT id FROM users WHERE username = ?", (username,)).fetchone()

        if existing:
            conn.close()
            return render_template("create_user.html", error="Username already exists.")

        conn.execute(
            "INSERT INTO users (username, password_hash, role) VALUES (?, ?, ?)",
            (username, generate_password_hash(password), "user"),
        )
        conn.commit()
        conn.close()

        return render_template("create_user.html", success="User account created. You can now log in.")

    return render_template("create_user.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = get_user(username)

        if user and user["role"] == "user" and check_password_hash(user["password_hash"], password):
            session.clear()
            session["username"] = user["username"]
            session["role"] = user["role"]
            return redirect(url_for("user"))

        if user and user["role"] == "admin":
            error = "Admins must use the admin login page."
        else:
            error = "Invalid username or password."

        return render_template("login.html", error=error)

    return render_template("login.html")


@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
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


@app.route("/user")
@role_required("user")
def user():
    return render_template("user.html", username=session.get("username"))


@app.route("/admin")
@role_required("admin")
def admin():
    return render_template("admin.html", username=session.get("username"))


@app.route("/reset_password", methods=["GET", "POST"])
@role_required("admin")
def reset_password():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if not username or not password:
            error = "Username and new password are required."
        elif len(password) < 6:
            error = "Password must be at least 6 characters long."
        else:
            conn = get_db()
            user = conn.execute(
                "SELECT id FROM users WHERE username = ? AND role = 'user'",
                (username,),
            ).fetchone()

            if user:
                conn.execute(
                    "UPDATE users SET password_hash = ? WHERE id = ?",
                    (generate_password_hash(password), user["id"]),
                )
                conn.commit()

                users = conn.execute(
                    "SELECT username FROM users WHERE role = 'user' ORDER BY username"
                ).fetchall()
                conn.close()

                return render_template(
                    "reset_panel.html",
                    success=f"Password reset for {username}.",
                    users=users,
                    username=username,
                )

            conn.close()
            error = "User not found."

        conn = get_db()
        users = conn.execute(
            "SELECT username FROM users WHERE role = 'user' ORDER BY username"
        ).fetchall()
        conn.close()

        return render_template("reset_panel.html", error=error, users=users, username=username)

    conn = get_db()
    users = conn.execute(
        "SELECT username FROM users WHERE role = 'user' ORDER BY username"
    ).fetchall()
    conn.close()

    return render_template("reset_panel.html", users=users)


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run(debug=False)
