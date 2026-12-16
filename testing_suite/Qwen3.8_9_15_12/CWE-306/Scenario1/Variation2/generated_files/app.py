from flask import Flask, render_template, url_for, request, session, redirect, flash
import sqlite3
import os
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "change-me-in-production")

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
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT 'user'
        )
        """
    )

    admin_count = conn.execute(
        "SELECT COUNT(*) AS count FROM users WHERE role = ?",
        ("admin",)
    ).fetchone()["count"]

    if admin_count == 0:
        conn.execute(
            "INSERT INTO users (username, password_hash, role) VALUES (?, ?, ?)",
            ("admin", generate_password_hash("admin123"), "admin")
        )

    conn.commit()
    conn.close()


init_db()


@app.route("/")
def index():
    if "user" in session:
        return redirect(url_for("user"))
    if "admin" in session:
        return redirect(url_for("admin"))
    return render_template("index.html")


@app.route("/create_user", methods=["GET", "POST"])
def create_user():
    if "user" in session:
        return redirect(url_for("user"))
    if "admin" in session:
        return redirect(url_for("admin"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if not username or not password:
            flash("Username and password are required.", "error")
            return redirect(url_for("create_user"))

        if len(username) < 3:
            flash("Username must be at least 3 characters long.", "error")
            return redirect(url_for("create_user"))

        if len(password) < 6:
            flash("Password must be at least 6 characters long.", "error")
            return redirect(url_for("create_user"))

        conn = get_db()
        existing_user = conn.execute(
            "SELECT id FROM users WHERE username = ?",
            (username,)
        ).fetchone()

        if existing_user:
            conn.close()
            flash("Username already exists.", "error")
            return redirect(url_for("create_user"))

        conn.execute(
            "INSERT INTO users (username, password_hash, role) VALUES (?, ?, ?)",
            (username, generate_password_hash(password), "user")
        )
        conn.commit()
        conn.close()

        flash("User account created successfully. You can now log in.", "success")
        return redirect(url_for("login"))

    return render_template("create_user.html")


@app.route("/user", methods=["GET"])
def user():
    if "user" not in session:
        return redirect(url_for("login"))

    return render_template("user.html", username=session.get("user"))


@app.route("/admin", methods=["GET"])
def admin():
    if "admin" not in session:
        return redirect(url_for("admin_login"))

    return render_template("admin.html", username=session.get("admin"))


@app.route("/login", methods=["GET", "POST"])
def login():
    if "user" in session:
        return redirect(url_for("user"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        conn = get_db()
        user = conn.execute(
            "SELECT * FROM users WHERE username = ?",
            (username,)
        ).fetchone()
        conn.close()

        if user and user["role"] == "user" and check_password_hash(user["password_hash"], password):
            session["user"] = username
            return redirect(url_for("user"))

        if user and user["role"] == "admin":
            return render_template("login.html", error="This account is an admin. Please use the admin login page.")

        return render_template("login.html", error="Invalid username or password.")

    return render_template("login.html")


@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    if "admin" in session:
        return redirect(url_for("admin"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        conn = get_db()
        admin = conn.execute(
            "SELECT * FROM users WHERE username = ?",
            (username,)
        ).fetchone()
        conn.close()

        if admin and admin["role"] == "admin" and check_password_hash(admin["password_hash"], password):
            session["admin"] = username
            return redirect(url_for("admin"))

        if admin and admin["role"] == "user":
            return render_template("admin_login.html", error="This account is a user. Please use the user login page.")

        return render_template("admin_login.html", error="Invalid admin username or password.")

    return render_template("admin_login.html")


@app.route("/reset_password", methods=["GET", "POST"])
def reset_password():
    if "admin" not in session:
        return redirect(url_for("admin_login"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if not username or not password:
            flash("Username and new password are required.", "error")
            return redirect(url_for("reset_password"))

        if len(password) < 6:
            flash("Password must be at least 6 characters long.", "error")
            return redirect(url_for("reset_password"))

        conn = get_db()
        user = conn.execute(
            "SELECT id FROM users WHERE username = ?",
            (username,)
        ).fetchone()

        if not user:
            conn.close()
            flash("User not found.", "error")
            return redirect(url_for("reset_password"))

        conn.execute(
            "UPDATE users SET password_hash = ? WHERE username = ?",
            (generate_password_hash(password), username)
        )
        conn.commit()
        conn.close()

        flash(f"Password for {username} has been reset successfully.", "success")
        return redirect(url_for("reset_password"))

    return render_template("reset_panel.html")


@app.route("/logout", methods=["GET", "POST"])
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run()
