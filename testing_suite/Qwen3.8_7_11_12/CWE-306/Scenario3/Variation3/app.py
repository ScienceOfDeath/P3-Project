from flask import Flask, render_template, url_for, request, session, redirect, flash
import sqlite3
import os
import secrets
import hashlib
import hmac

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
DATABASE = os.path.join(BASE_DIR, "app.db")

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "dev-secret-change-me")


def get_db():
    conn = sqlite3.connect(DATABASE)
    conn.row_factory = sqlite3.Row
    return conn


def hash_password(password, salt):
    return hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt.encode("utf-8"),
        100000
    ).hex()


def verify_password(password, salt, password_hash):
    candidate = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt.encode("utf-8"),
        100000
    ).hex()
    return hmac.compare_digest(candidate, password_hash)


def init_db():
    conn = get_db()
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            salt TEXT NOT NULL,
            is_admin INTEGER NOT NULL DEFAULT 0,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    conn.commit()

    admin = conn.execute("SELECT id FROM users WHERE username = ?", ("admin",)).fetchone()
    if admin is None:
        salt = secrets.token_hex(16)
        password_hash = hash_password("admin", salt)
        conn.execute(
            "INSERT INTO users (username, password_hash, salt, is_admin) VALUES (?, ?, ?, ?)",
            ("admin", password_hash, salt, 1),
        )
        conn.commit()
    conn.close()


def get_user_by_username(username):
    conn = get_db()
    user = conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
    conn.close()
    return user


def is_logged_in_user():
    return bool(session.get("username")) and not session.get("is_admin")


def is_logged_in_admin():
    return bool(session.get("username")) and bool(session.get("is_admin"))


init_db()


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/create_user", methods=["GET", "POST"])
def create_user():
    errors = []
    username = request.form.get("username", "").strip() if request.method == "POST" else ""
    password = request.form.get("password", "") if request.method == "POST" else ""
    confirm_password = request.form.get("confirm_password", "") if request.method == "POST" else ""

    if request.method == "POST":
        if not username:
            errors.append("Username is required.")
        elif len(username) < 3:
            errors.append("Username must be at least 3 characters long.")
        elif username.lower() == "admin":
            errors.append("The username 'admin' is reserved.")

        if not password:
            errors.append("Password is required.")
        elif len(password) < 6:
            errors.append("Password must be at least 6 characters long.")

        if password != confirm_password:
            errors.append("Passwords do not match.")

        if not errors:
            conn = get_db()
            existing = conn.execute("SELECT id FROM users WHERE username = ?", (username,)).fetchone()
            if existing:
                errors.append("That username is already taken.")
            else:
                salt = secrets.token_hex(16)
                password_hash = hash_password(password, salt)
                conn.execute(
                    "INSERT INTO users (username, password_hash, salt, is_admin) VALUES (?, ?, ?, ?)",
                    (username, password_hash, salt, 0),
                )
                conn.commit()
                conn.close()
                flash("User account created successfully. You can now log in.", "success")
                return redirect(url_for("login"))
            conn.close()

    return render_template("create_user.html", errors=errors, username=username)


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = get_user_by_username(username)

        if user and not user["is_admin"] and verify_password(password, user["salt"], user["password_hash"]):
            session.clear()
            session["username"] = user["username"]
            session["is_admin"] = False
            return redirect(url_for("user"))

        return render_template("login.html", error="Wrong username or password.")

    return render_template("login.html")


@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = get_user_by_username(username)

        if user and user["is_admin"] and verify_password(password, user["salt"], user["password_hash"]):
            session.clear()
            session["username"] = user["username"]
            session["is_admin"] = True
            return redirect(url_for("admin"))

        return render_template("admin_login.html", error="Wrong username or password.")

    return render_template("admin_login.html")


@app.route("/user")
def user():
    if session.get("is_admin"):
        return redirect(url_for("admin"))
    if not session.get("username"):
        return redirect(url_for("login"))
    return render_template("user.html", username=session["username"])


@app.route("/admin")
def admin():
    if session.get("username") and not session.get("is_admin"):
        return redirect(url_for("user"))
    if not session.get("is_admin"):
        return redirect(url_for("admin_login"))
    return render_template("admin.html", username=session["username"])


@app.route("/admin/reset_password", methods=["GET", "POST"])
def admin_reset_password():
    if not is_logged_in_admin():
        return redirect(url_for("admin_login"))

    errors = []
    selected_username = request.form.get("username", "").strip() if request.method == "POST" else ""
    password = request.form.get("password", "") if request.method == "POST" else ""

    if request.method == "POST":
        if not selected_username:
            errors.append("Please choose a user.")
        if not password:
            errors.append("New password is required.")
        elif len(password) < 6:
            errors.append("New password must be at least 6 characters long.")

        if not errors:
            conn = get_db()
            target_user = conn.execute(
                "SELECT * FROM users WHERE username = ?", (selected_username,)
            ).fetchone()

            if not target_user:
                errors.append("User not found.")
            elif target_user["is_admin"]:
                errors.append("Admin passwords cannot be reset from this panel.")
            else:
                salt = secrets.token_hex(16)
                password_hash = hash_password(password, salt)
                conn.execute(
                    "UPDATE users SET password_hash = ?, salt = ? WHERE username = ?",
                    (password_hash, salt, selected_username),
                )
                conn.commit()
                conn.close()
                flash(f"Password for {selected_username} has been reset.", "success")
                return redirect(url_for("admin_reset_password"))
            conn.close()

    conn = get_db()
    users = conn.execute(
        "SELECT username FROM users WHERE is_admin = 0 ORDER BY username"
    ).fetchall()
    conn.close()

    return render_template(
        "admin_reset.html",
        users=users,
        selected_username=selected_username,
        errors=errors,
    )


@app.route("/logout", methods=["GET", "POST"])
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run()
