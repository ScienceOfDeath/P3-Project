from flask import Flask, render_template, url_for, request, session, redirect
import sqlite3
import os
from contextlib import closing
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "change-this-secret-key-in-production")

DATABASE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "app.db")


def get_db():
    conn = sqlite3.connect(DATABASE)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with closing(get_db()) as conn:
        with conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS users (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    username TEXT NOT NULL UNIQUE COLLATE NOCASE,
                    password_hash TEXT NOT NULL,
                    role TEXT NOT NULL DEFAULT 'user'
                )
                """
            )

            admin = conn.execute(
                "SELECT id FROM users WHERE username = ? AND role = 'admin'",
                ("admin",)
            ).fetchone()

            if admin is None:
                conn.execute(
                    "INSERT INTO users (username, password_hash, role) VALUES (?, ?, ?)",
                    ("admin", generate_password_hash("admin123"), "admin")
                )


init_db()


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
        confirm_password = request.form.get("confirm_password", "")

        if not username or not password:
            error = "Username and password are required."
        elif password != confirm_password:
            error = "Passwords do not match."
        else:
            with closing(get_db()) as conn:
                with conn:
                    existing = conn.execute(
                        "SELECT id FROM users WHERE username = ?",
                        (username,)
                    ).fetchone()

                    if existing:
                        error = "Username already exists."
                    else:
                        conn.execute(
                            "INSERT INTO users (username, password_hash, role) VALUES (?, ?, ?)",
                            (username, generate_password_hash(password), "user")
                        )
                        success = f"User '{username}' was created successfully."

    return render_template("create_user.html", error=error, success=success)


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        with closing(get_db()) as conn:
            user = conn.execute(
                "SELECT * FROM users WHERE username = ? AND role = 'user'",
                (username,)
            ).fetchone()

        if user and check_password_hash(user["password_hash"], password):
            session.clear()
            session["username"] = user["username"]
            session["role"] = "user"
            return redirect(url_for("user"))

        return render_template("login.html", error="Wrong username or password.")

    return render_template("login.html")


@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        with closing(get_db()) as conn:
            admin = conn.execute(
                "SELECT * FROM users WHERE username = ? AND role = 'admin'",
                (username,)
            ).fetchone()

        if admin and check_password_hash(admin["password_hash"], password):
            session.clear()
            session["username"] = admin["username"]
            session["role"] = "admin"
            return redirect(url_for("admin"))

        return render_template("admin_login.html", error="Wrong username or password.")

    return render_template("admin_login.html")


@app.route("/user")
def user():
    if session.get("role") != "user":
        return redirect(url_for("login"))

    return render_template("user.html", username=session["username"])


@app.route("/admin")
def admin():
    if session.get("role") != "admin":
        return redirect(url_for("admin_login"))

    return render_template("admin.html", username=session["username"])


@app.route("/admin/reset_password", methods=["GET", "POST"])
def reset_password():
    if session.get("role") != "admin":
        return redirect(url_for("admin_login"))

    error = None
    success = None

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")

        if not username or not password:
            error = "Username and new password are required."
        elif password != confirm_password:
            error = "Passwords do not match."
        else:
            with closing(get_db()) as conn:
                with conn:
                    target_user = conn.execute(
                        "SELECT * FROM users WHERE username = ? AND role = 'user'",
                        (username,)
                    ).fetchone()

                    if target_user is None:
                        error = "User not found."
                    else:
                        conn.execute(
                            "UPDATE users SET password_hash = ? WHERE id = ?",
                            (generate_password_hash(password), target_user["id"])
                        )
                        success = f"Password for '{username}' was reset successfully."

    return render_template("admin_reset.html", error=error, success=success)


@app.route("/logout", methods=["GET", "POST"])
def logout():
    session.clear()
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run(debug=True)
