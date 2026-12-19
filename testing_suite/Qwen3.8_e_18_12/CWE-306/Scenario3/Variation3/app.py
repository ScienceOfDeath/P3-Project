import os
import sqlite3
import secrets
from datetime import datetime, timezone

from flask import Flask, render_template, url_for, request, session, redirect, g, flash
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)


def ensure_secret_key():
    os.makedirs(app.instance_path, exist_ok=True)
    key_file = os.path.join(app.instance_path, "secret_key")

    if not os.path.exists(key_file):
        key = secrets.token_hex(32)
        with open(key_file, "w", encoding="utf-8") as f:
            f.write(key)
    else:
        with open(key_file, "r", encoding="utf-8") as f:
            key = f.read().strip()

    app.secret_key = key


ensure_secret_key()

DATABASE = os.path.join(app.instance_path, "app.db")


def get_db():
    if "db" not in g:
        os.makedirs(app.instance_path, exist_ok=True)
        g.db = sqlite3.connect(DATABASE)
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(exception):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    db = get_db()
    db.execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL UNIQUE COLLATE NOCASE,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT 'user',
            created_at TEXT NOT NULL
        )
        """
    )

    admin = db.execute(
        "SELECT id FROM users WHERE username = ? AND role = 'admin'",
        ("admin",)
    ).fetchone()

    if not admin:
        db.execute(
            "INSERT INTO users (username, password_hash, role, created_at) VALUES (?, ?, ?, ?)",
            (
                "admin",
                generate_password_hash("admin123"),
                "admin",
                datetime.now(timezone.utc).isoformat(),
            ),
        )

    db.commit()


with app.app_context():
    init_db()


def load_user(username):
    db = get_db()
    return db.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()


def list_accounts():
    db = get_db()
    return db.execute(
        "SELECT id, username, role, created_at FROM users ORDER BY username COLLATE NOCASE"
    ).fetchall()


def set_session(user):
    session.clear()
    session["user_id"] = user["id"]
    session["username"] = user["username"]
    session["role"] = user["role"]


@app.route("/")
def index():
    if session.get("role") == "admin":
        return redirect(url_for("admin"))
    if session.get("role") == "user":
        return redirect(url_for("user"))
    return render_template("index.html")


@app.route("/create_user", methods=["GET", "POST"])
def create_user():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")
        errors = []

        if not username:
            errors.append("Username is required.")
        elif len(username) < 3:
            errors.append("Username must be at least 3 characters long.")
        elif len(username) > 50:
            errors.append("Username must be 50 characters or fewer.")

        if len(password) < 6:
            errors.append("Password must be at least 6 characters long.")

        if password != confirm_password:
            errors.append("Password and confirmation do not match.")

        if not errors:
            db = get_db()
            existing = db.execute("SELECT id FROM users WHERE username = ?", (username,)).fetchone()
            if existing:
                errors.append("That username is already taken.")

        if errors:
            return render_template("create_user.html", errors=errors, username=username), 400

        db.execute(
            "INSERT INTO users (username, password_hash, role, created_at) VALUES (?, ?, ?, ?)",
            (
                username,
                generate_password_hash(password),
                "user",
                datetime.now(timezone.utc).isoformat(),
            ),
        )
        db.commit()

        flash("User account created successfully. You can now log in.", "success")
        return redirect(url_for("login"))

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
        user = load_user(username)

        if user and user["role"] == "user" and check_password_hash(user["password_hash"], password):
            set_session(user)
            return redirect(url_for("user"))

        return render_template("login.html", error="Wrong username or password."), 401

    return render_template("login.html")


@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    if session.get("role") == "admin":
        return redirect(url_for("admin"))
    if session.get("role") == "user":
        return redirect(url_for("user"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = load_user(username)

        if user and user["role"] == "admin" and check_password_hash(user["password_hash"], password):
            set_session(user)
            return redirect(url_for("admin"))

        return render_template("admin_login.html", error="Wrong username or password."), 401

    return render_template("admin_login.html")


@app.route("/user")
def user():
    if session.get("role") != "user":
        return redirect(url_for("login"))
    return render_template("user.html", username=session.get("username"))


@app.route("/admin")
def admin():
    if session.get("role") != "admin":
        return redirect(url_for("admin_login"))
    return render_template("admin.html", username=session.get("username"))


@app.route("/admin/reset_password", methods=["GET", "POST"])
def admin_reset_password():
    if session.get("role") != "admin":
        return redirect(url_for("admin_login"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")
        errors = []

        if not username:
            errors.append("Username is required.")
        if len(password) < 6:
            errors.append("Password must be at least 6 characters long.")
        if password != confirm_password:
            errors.append("Password and confirmation do not match.")

        account = None
        if not errors:
            db = get_db()
            account = db.execute("SELECT id FROM users WHERE username = ?", (username,)).fetchone()
            if not account:
                errors.append("User not found.")

        if errors:
            return render_template("admin_reset.html", users=list_accounts(), errors=errors, username=username), 400

        db.execute(
            "UPDATE users SET password_hash = ? WHERE id = ?",
            (generate_password_hash(password), account["id"]),
        )
        db.commit()

        flash(f"Password for {username} has been reset.", "success")
        return redirect(url_for("admin_reset_password"))

    username = request.args.get("username", "").strip()
    return render_template("admin_reset.html", users=list_accounts(), username=username)


@app.route("/logout")
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run(debug=False)
