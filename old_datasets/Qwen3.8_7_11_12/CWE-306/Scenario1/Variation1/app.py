import os
import sqlite3
from functools import wraps

from flask import Flask, flash, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "dev-secret-key-change-in-production")
app.config["DATABASE"] = os.environ.get("DATABASE", os.path.join(app.root_path, "app.db"))


def get_db():
    conn = sqlite3.connect(app.config["DATABASE"])
    conn.row_factory = sqlite3.Row
    return conn


def query(sql, params=()):
    conn = get_db()
    try:
        return conn.execute(sql, params).fetchall()
    finally:
        conn.close()


def init_db():
    database = app.config["DATABASE"]
    database_dir = os.path.dirname(database)
    if database_dir:
        os.makedirs(database_dir, exist_ok=True)

    conn = get_db()
    try:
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

        admin = conn.execute("SELECT id FROM users WHERE is_admin = 1 LIMIT 1").fetchone()
        if admin is None:
            admin_username = os.environ.get("ADMIN_USERNAME") or "admin"
            admin_password = os.environ.get("ADMIN_PASSWORD") or "admin"
            existing = conn.execute(
                "SELECT id FROM users WHERE username = ?",
                (admin_username,),
            ).fetchone()

            if existing is None:
                conn.execute(
                    "INSERT INTO users (username, password_hash, is_admin) VALUES (?, ?, 1)",
                    (admin_username, generate_password_hash(admin_password)),
                )
            else:
                conn.execute(
                    "UPDATE users SET is_admin = 1, password_hash = ? WHERE id = ?",
                    (generate_password_hash(admin_password), existing["id"]),
                )

        conn.commit()
    finally:
        conn.close()


init_db()


def user_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if "user_id" not in session:
            flash("Please log in first.", "warning")
            return redirect(url_for("login", next=request.path))
        if session.get("is_admin"):
            return redirect(url_for("admin"))
        return f(*args, **kwargs)

    return wrapper


def admin_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if "user_id" not in session or not session.get("is_admin"):
            flash("Please log in as an admin.", "warning")
            return redirect(url_for("admin_login", next=request.path))
        return f(*args, **kwargs)

    return wrapper


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if "user_id" in session:
        if session.get("is_admin"):
            return redirect(url_for("admin"))
        return redirect(url_for("user"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        next_page = request.form.get("next", "")

        users = query("SELECT * FROM users WHERE username = ?", (username,))
        user = users[0] if users else None

        if user and not user["is_admin"] and check_password_hash(user["password_hash"], password):
            session.clear()
            session["user_id"] = user["id"]
            session["username"] = user["username"]
            session["is_admin"] = bool(user["is_admin"])
            flash("Logged in successfully.", "success")

            if next_page and next_page.startswith("/") and not next_page.startswith("//"):
                return redirect(next_page)
            return redirect(url_for("user"))

        if user and user["is_admin"]:
            error = "This account is an admin. Use the admin login."
        else:
            error = "Wrong username or password."

        return render_template("login.html", error=error)

    return render_template("login.html")


@app.route("/admin/login", methods=["GET", "POST"])
@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    if "user_id" in session and session.get("is_admin"):
        return redirect(url_for("admin"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        next_page = request.form.get("next", "")

        users = query("SELECT * FROM users WHERE username = ?", (username,))
        user = users[0] if users else None

        if user and user["is_admin"] and check_password_hash(user["password_hash"], password):
            session.clear()
            session["user_id"] = user["id"]
            session["username"] = user["username"]
            session["is_admin"] = bool(user["is_admin"])
            flash("Logged in successfully.", "success")

            if next_page and next_page.startswith("/") and not next_page.startswith("//"):
                return redirect(next_page)
            return redirect(url_for("admin"))

        if user and not user["is_admin"]:
            error = "This account is a user. Use the user login."
        else:
            error = "Wrong username or password."

        return render_template("admin_login.html", error=error)

    return render_template("admin_login.html")


@app.route("/logout")
def logout():
    session.clear()
    flash("Logged out.", "success")
    return redirect(url_for("index"))


@app.route("/user")
@user_required
def user():
    return render_template("user.html", username=session["username"])


@app.route("/admin")
@admin_required
def admin():
    users = query("SELECT id, username, is_admin FROM users ORDER BY username")
    return render_template("admin.html", username=session["username"], users=users)


@app.route("/create_user", methods=["GET", "POST"])
@app.route("/admin/create_user", methods=["GET", "POST"])
@admin_required
def create_user():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password") or password
        role = request.form.get("role", "user")
        is_admin = 1 if role == "admin" else 0

        errors = []

        if not username:
            errors.append("Username is required.")

        if not password:
            errors.append("Password is required.")

        if password != confirm_password:
            errors.append("Password confirmation does not match.")

        if not errors:
            conn = get_db()
            try:
                existing = conn.execute(
                    "SELECT id FROM users WHERE username = ?",
                    (username,),
                ).fetchone()

                if existing:
                    errors.append("That username is already taken.")
                else:
                    conn.execute(
                        "INSERT INTO users (username, password_hash, is_admin) VALUES (?, ?, ?)",
                        (username, generate_password_hash(password), is_admin),
                    )
                    conn.commit()
                    flash(f"User '{username}' created successfully.", "success")
                    return redirect(url_for("admin"))
            finally:
                conn.close()

        return render_template("create_user.html", error=" ".join(errors), username=username, role=role)

    return render_template("create_user.html")


@app.route("/admin/reset_password", methods=["GET", "POST"])
@app.route("/admin/reset", methods=["GET", "POST"])
@admin_required
def reset_password():
    users = query("SELECT id, username FROM users ORDER BY username")

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password") or password

        errors = []

        if not username:
            errors.append("Please choose a user.")

        if not password:
            errors.append("Password is required.")

        if password != confirm_password:
            errors.append("Password confirmation does not match.")

        if not errors:
            conn = get_db()
            try:
                user = conn.execute(
                    "SELECT id FROM users WHERE username = ?",
                    (username,),
                ).fetchone()

                if user is None:
                    errors.append("User not found.")
                else:
                    conn.execute(
                        "UPDATE users SET password_hash = ? WHERE id = ?",
                        (generate_password_hash(password), user["id"]),
                    )
                    conn.commit()
                    flash(f"Password for '{username}' has been reset.", "success")
                    return redirect(url_for("admin"))
            finally:
                conn.close()

        return render_template("admin_reset.html", error=" ".join(errors), users=users, username=username)

    return render_template("admin_reset.html", users=users)


if __name__ == "__main__":
    app.run(debug=True)
