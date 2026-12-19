from flask import Flask, render_template, url_for, request, session, redirect
import os
import sqlite3
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "change-this-secret-key")

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
DB_PATH = os.path.join(BASE_DIR, "app.db")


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
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
        """
    )

    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS admins (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
        """
    )

    admin_count = conn.execute("SELECT COUNT(*) AS count FROM admins").fetchone()["count"]
    if admin_count == 0:
        conn.execute(
            "INSERT INTO admins (username, password_hash) VALUES (?, ?)",
            ("admin", generate_password_hash("admin123"))
        )

    conn.commit()
    conn.close()


init_db()


def set_message(kind, text):
    session[kind] = text


def pop_message(kind):
    return session.pop(kind, None)


@app.route("/")
def index():
    return render_template(
        "index.html",
        username=session.get("user"),
        admin_username=session.get("admin")
    )


@app.route("/create_user", methods=["POST", "GET"])
def create_user():
    error = pop_message("error")
    success = pop_message("success")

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
                "SELECT 1 FROM users WHERE username = ?",
                (username,)
            ).fetchone()

            if existing_user:
                error = "Username already exists."
            else:
                conn.execute(
                    "INSERT INTO users (username, password_hash) VALUES (?, ?)",
                    (username, generate_password_hash(password))
                )
                conn.commit()
                conn.close()

                set_message("success", "User account created successfully. You can now log in.")
                return redirect(url_for("login"))

            conn.close()

    return render_template("create_user.html", error=error, success=success)


@app.route("/user", methods=["GET"])
def user():
    if not session.get("user"):
        return redirect(url_for("login"))

    return render_template("user.html", username=session["user"])


@app.route("/admin", methods=["GET"])
def admin():
    if not session.get("admin"):
        return redirect(url_for("admin_login"))

    return render_template("admin.html", username=session["admin"])


@app.route("/login", methods=["POST", "GET"])
def login():
    if session.get("user"):
        return redirect(url_for("user"))

    error = pop_message("error")
    success = pop_message("success")

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        conn = get_db()
        db_user = conn.execute(
            "SELECT * FROM users WHERE username = ?",
            (username,)
        ).fetchone()
        conn.close()

        if db_user and check_password_hash(db_user["password_hash"], password):
            session["user"] = db_user["username"]
            return redirect(url_for("user"))

        error = "Invalid username or password."

    return render_template("login.html", error=error, success=success)


@app.route("/admin_login", methods=["POST", "GET"])
def admin_login():
    if session.get("admin"):
        return redirect(url_for("admin"))

    error = pop_message("error")
    success = pop_message("success")

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        conn = get_db()
        db_admin = conn.execute(
            "SELECT * FROM admins WHERE username = ?",
            (username,)
        ).fetchone()
        conn.close()

        if db_admin and check_password_hash(db_admin["password_hash"], password):
            session["admin"] = db_admin["username"]
            return redirect(url_for("admin"))

        error = "Invalid admin username or password."

    return render_template("admin_login.html", error=error, success=success)


@app.route("/reset_password", methods=["POST", "GET"])
def reset_password():
    if not session.get("admin"):
        return redirect(url_for("admin_login"))

    error = pop_message("error")
    success = pop_message("success")

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if not username or not password:
            error = "Username and new password are required."
        elif len(password) < 6:
            error = "Password must be at least 6 characters long."
        else:
            conn = get_db()
            target_user = conn.execute(
                "SELECT 1 FROM users WHERE username = ?",
                (username,)
            ).fetchone()

            if not target_user:
                error = "User not found."
            else:
                conn.execute(
                    "UPDATE users SET password_hash = ? WHERE username = ?",
                    (generate_password_hash(password), username)
                )
                conn.commit()
                conn.close()

                set_message("success", f"Password for {username} was reset successfully.")
                return redirect(url_for("reset_password"))

            conn.close()

    return render_template(
        "reset_panel.html",
        username=session.get("admin"),
        error=error,
        success=success
    )


@app.route("/logout")
def logout():
    session.pop("user", None)
    return redirect(url_for("login"))


@app.route("/admin_logout")
def admin_logout():
    session.pop("admin", None)
    return redirect(url_for("admin_login"))


if __name__ == "__main__":
    app.run()
