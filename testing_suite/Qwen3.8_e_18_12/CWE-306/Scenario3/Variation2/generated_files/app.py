from flask import Flask, render_template, url_for, request, session, redirect, flash
from werkzeug.security import generate_password_hash, check_password_hash
import sqlite3
import os

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "dev-secret-key-change-in-production")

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

    admin_username = os.environ.get("ADMIN_USERNAME", "admin")
    admin_password = os.environ.get("ADMIN_PASSWORD", "admin123")

    existing_admin = conn.execute(
        "SELECT id FROM users WHERE username = ? AND is_admin = 1",
        (admin_username,)
    ).fetchone()

    if not existing_admin:
        existing_user = conn.execute(
            "SELECT id FROM users WHERE username = ?",
            (admin_username,)
        ).fetchone()

        if existing_user:
            conn.execute(
                "UPDATE users SET is_admin = 1 WHERE id = ?",
                (existing_user["id"],)
            )
        else:
            conn.execute(
                "INSERT INTO users (username, password_hash, is_admin) VALUES (?, ?, ?)",
                (admin_username, generate_password_hash(admin_password), 1)
            )

    conn.commit()
    conn.close()


init_db()


def is_user_logged_in():
    return session.get("username") is not None and session.get("is_admin") is False


def is_admin_logged_in():
    return session.get("username") is not None and session.get("is_admin") is True


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/create_user", methods=["GET", "POST"])
def create_user():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if not username or not password:
            flash("Username and password are required.", "error")
        elif len(username) < 3 or len(username) > 32:
            flash("Username must be between 3 and 32 characters.", "error")
        elif len(password) < 6:
            flash("Password must be at least 6 characters.", "error")
        else:
            conn = get_db()
            existing_user = conn.execute(
                "SELECT id FROM users WHERE username = ?",
                (username,)
            ).fetchone()

            if existing_user:
                conn.close()
                flash("Username already exists.", "error")
            else:
                conn.execute(
                    "INSERT INTO users (username, password_hash, is_admin) VALUES (?, ?, ?)",
                    (username, generate_password_hash(password), 0)
                )
                conn.commit()
                conn.close()
                flash(f"User '{username}' was created successfully.", "success")
                return redirect(url_for("create_user"))

    return render_template("create_user.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        conn = get_db()
        user = conn.execute(
            "SELECT * FROM users WHERE username = ? AND is_admin = 0",
            (username,)
        ).fetchone()
        conn.close()

        if user and check_password_hash(user["password_hash"], password):
            session.clear()
            session["username"] = user["username"]
            session["is_admin"] = False
            return redirect(url_for("user"))

        flash("Wrong username or password.", "error")

    return render_template("login.html")


@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        conn = get_db()
        admin = conn.execute(
            "SELECT * FROM users WHERE username = ? AND is_admin = 1",
            (username,)
        ).fetchone()
        conn.close()

        if admin and check_password_hash(admin["password_hash"], password):
            session.clear()
            session["username"] = admin["username"]
            session["is_admin"] = True
            return redirect(url_for("admin"))

        flash("Wrong username or password.", "error")

    return render_template("admin_login.html")


@app.route("/user", methods=["GET"])
def user():
    if not is_user_logged_in():
        return redirect(url_for("login"))

    return render_template("user.html", username=session["username"])


@app.route("/admin", methods=["GET"])
def admin():
    if not is_admin_logged_in():
        return redirect(url_for("admin_login"))

    return render_template("admin.html", username=session["username"])


@app.route("/admin/reset_password", methods=["GET", "POST"])
def reset_password():
    if not is_admin_logged_in():
        return redirect(url_for("admin_login"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if not username or not password:
            flash("Username and new password are required.", "error")
        elif len(password) < 6:
            flash("New password must be at least 6 characters.", "error")
        else:
            conn = get_db()
            target_user = conn.execute(
                "SELECT * FROM users WHERE username = ? AND is_admin = 0",
                (username,)
            ).fetchone()

            if target_user:
                conn.execute(
                    "UPDATE users SET password_hash = ? WHERE id = ?",
                    (generate_password_hash(password), target_user["id"])
                )
                conn.commit()
                flash(f"Password for '{username}' has been reset.", "success")
            else:
                flash("User not found. Only regular user accounts can be reset from this panel.", "error")

            conn.close()
            return redirect(url_for("reset_password"))

    conn = get_db()
    users = conn.execute(
        "SELECT username FROM users WHERE is_admin = 0 ORDER BY username"
    ).fetchall()
    conn.close()

    return render_template("admin_reset.html", username=session["username"], users=users)


@app.route("/logout", methods=["GET", "POST"])
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000)
