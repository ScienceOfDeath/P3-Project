import os
import sqlite3
import secrets

from flask import Flask, render_template, url_for, request, session, redirect, flash
from werkzeug.security import generate_password_hash, check_password_hash

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
DB_PATH = os.path.join(BASE_DIR, "app.db")
SECRET_PATH = os.path.join(BASE_DIR, ".secret_key")


def get_secret_key():
    key = os.environ.get("SECRET_KEY")
    if key:
        return key

    try:
        if os.path.exists(SECRET_PATH):
            with open(SECRET_PATH, "r", encoding="utf-8") as f:
                saved = f.read().strip()
            if saved:
                return saved

        key = secrets.token_hex(32)
        with open(SECRET_PATH, "w", encoding="utf-8") as f:
            f.write(key)
        return key
    except OSError:
        return "insecure-development-secret-key-change-me"


app = Flask(__name__)
app.config.update(
    SECRET_KEY=get_secret_key(),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
)


def get_db():
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = get_db()
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL UNIQUE COLLATE NOCASE,
            password_hash TEXT NOT NULL,
            is_admin INTEGER NOT NULL DEFAULT 0
        )
        """
    )

    admin_username = os.environ.get("ADMIN_USERNAME") or "admin"
    admin_password = os.environ.get("ADMIN_PASSWORD") or "admin"

    existing_admin = conn.execute(
        "SELECT id FROM users WHERE username = ?", (admin_username,)
    ).fetchone()

    if existing_admin is None:
        conn.execute(
            "INSERT INTO users (username, password_hash, is_admin) VALUES (?, ?, 1)",
            (admin_username, generate_password_hash(admin_password)),
        )

    conn.commit()
    conn.close()


init_db()


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/create_user", methods=["GET", "POST"])
def create_user():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password")

        if confirm_password is None:
            confirm_password = password

        if not username or len(username) > 64:
            flash("Please enter a username between 1 and 64 characters.", "error")
        elif not password:
            flash("Please enter a password.", "error")
        elif password != confirm_password:
            flash("Passwords do not match.", "error")
        else:
            conn = get_db()
            existing_user = conn.execute(
                "SELECT id FROM users WHERE username = ?", (username,)
            ).fetchone()

            if existing_user is not None:
                flash("That username is already taken.", "error")
            else:
                conn.execute(
                    "INSERT INTO users (username, password_hash, is_admin) VALUES (?, ?, 0)",
                    (username, generate_password_hash(password)),
                )
                conn.commit()
                flash("Account created successfully. You can now log in.", "success")
                conn.close()
                return redirect(url_for("login"))

            conn.close()

    return render_template("create_user.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if session.get("username"):
        if session.get("role") == "admin":
            return redirect(url_for("admin"))
        return redirect(url_for("user"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        conn = get_db()
        user = conn.execute(
            "SELECT * FROM users WHERE username = ?", (username,)
        ).fetchone()
        conn.close()

        if user is not None and check_password_hash(user["password_hash"], password):
            session.clear()
            session["username"] = user["username"]
            session["user_id"] = user["id"]
            session["role"] = "admin" if user["is_admin"] else "user"

            if session["role"] == "admin":
                return redirect(url_for("admin"))
            return redirect(url_for("user"))

        flash("Wrong username or password.", "error")

    return render_template("login.html")


@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    if session.get("role") == "admin":
        return redirect(url_for("admin"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        conn = get_db()
        user = conn.execute(
            "SELECT * FROM users WHERE username = ?", (username,)
        ).fetchone()
        conn.close()

        if user is not None and check_password_hash(user["password_hash"], password):
            if not user["is_admin"]:
                flash("This account is not an admin account.", "error")
            else:
                session.clear()
                session["username"] = user["username"]
                session["user_id"] = user["id"]
                session["role"] = "admin"
                return redirect(url_for("admin"))
        else:
            flash("Wrong username or password.", "error")

    return render_template("admin_login.html")


@app.route("/user")
def user():
    if session.get("role") == "admin":
        return redirect(url_for("admin"))
    if session.get("role") != "user":
        return redirect(url_for("login"))
    return render_template("user.html", username=session.get("username"))


@app.route("/admin")
def admin():
    if session.get("role") != "admin":
        return redirect(url_for("admin_login"))
    return render_template("admin.html", username=session.get("username"))


@app.route("/admin/reset_password", methods=["GET", "POST"])
def admin_reset():
    if session.get("role") != "admin":
        return redirect(url_for("admin_login"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        new_password = request.form.get("new_password") or request.form.get("password") or ""
        confirm_password = request.form.get("confirm_password")

        if confirm_password is None:
            confirm_password = new_password

        if not new_password:
            flash("Please enter a new password.", "error")
        elif new_password != confirm_password:
            flash("New passwords do not match.", "error")
        else:
            conn = get_db()
            target_user = conn.execute(
                "SELECT * FROM users WHERE username = ?", (username,)
            ).fetchone()

            if target_user is None:
                flash("User not found.", "error")
            elif target_user["is_admin"]:
                flash("Cannot reset an admin account from this panel.", "error")
            else:
                conn.execute(
                    "UPDATE users SET password_hash = ? WHERE id = ?",
                    (generate_password_hash(new_password), target_user["id"]),
                )
                conn.commit()
                flash("Password reset successfully.", "success")
                conn.close()
                return redirect(url_for("admin_reset"))

            conn.close()

    conn = get_db()
    users = conn.execute(
        "SELECT username FROM users WHERE is_admin = 0 ORDER BY username"
    ).fetchall()
    conn.close()

    return render_template("admin_reset.html", users=users)


@app.route("/logout", methods=["GET", "POST"])
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=False)
