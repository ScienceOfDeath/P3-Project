from flask import Flask, render_template, url_for, request, session, redirect, g
from werkzeug.security import generate_password_hash, check_password_hash
from functools import wraps
import os
import sqlite3

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "change-this-secret-key-in-production")

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
DATABASE = os.path.join(BASE_DIR, "app.db")


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DATABASE)
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(exception=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    db = sqlite3.connect(DATABASE)
    try:
        db.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL UNIQUE COLLATE NOCASE,
                password_hash TEXT NOT NULL,
                is_admin INTEGER NOT NULL DEFAULT 0
            )
            """
        )
        admin = db.execute("SELECT id FROM users WHERE username = 'admin'").fetchone()
        if admin is None:
            admin_password = os.environ.get("ADMIN_PASSWORD", "admin123")
            db.execute(
                "INSERT INTO users (username, password_hash, is_admin) VALUES (?, ?, 1)",
                ("admin", generate_password_hash(admin_password)),
            )
        db.commit()
    finally:
        db.close()


init_db()


def admin_required(view):
    @wraps(view)
    def wrapped_view(*args, **kwargs):
        if not session.get("user_id") or not session.get("is_admin"):
            return redirect(url_for("admin_login"))
        return view(*args, **kwargs)
    return wrapped_view


def user_required(view):
    @wraps(view)
    def wrapped_view(*args, **kwargs):
        if not session.get("user_id"):
            return redirect(url_for("login"))
        if session.get("is_admin"):
            return redirect(url_for("admin"))
        return view(*args, **kwargs)
    return wrapped_view


@app.route("/")
def index():
    return render_template("index.html", session=session)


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
        elif username.lower() == "admin":
            errors.append("That username is reserved.")

        if not password:
            errors.append("Password is required.")
        elif len(password) < 6:
            errors.append("Password must be at least 6 characters long.")

        if password != confirm_password:
            errors.append("Password and confirmation do not match.")

        if not errors:
            db = get_db()
            existing_user = db.execute("SELECT id FROM users WHERE username = ?", (username,)).fetchone()
            if existing_user:
                errors.append("That username is already taken.")
            else:
                db.execute(
                    "INSERT INTO users (username, password_hash, is_admin) VALUES (?, ?, 0)",
                    (username, generate_password_hash(password)),
                )
                db.commit()
                return render_template(
                    "create_user.html",
                    success="User account created successfully. You can now log in.",
                )

        return render_template("create_user.html", errors=errors, username=username)

    return render_template("create_user.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        db = get_db()
        user = db.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()

        if user and user["is_admin"]:
            error = "This account is an admin account. Please use the admin login page."
        elif user and check_password_hash(user["password_hash"], password):
            session.clear()
            session["user_id"] = user["id"]
            session["username"] = user["username"]
            session["is_admin"] = bool(user["is_admin"])
            return redirect(url_for("user"))
        else:
            error = "Wrong username or password."

        return render_template("login.html", error=error, username=username)

    return render_template("login.html")


@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        db = get_db()
        user = db.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()

        if user and user["is_admin"] and check_password_hash(user["password_hash"], password):
            session.clear()
            session["user_id"] = user["id"]
            session["username"] = user["username"]
            session["is_admin"] = True
            return redirect(url_for("admin"))

        return render_template("admin_login.html", error="Wrong admin username or password.", username=username)

    return render_template("admin_login.html")


@app.route("/user")
@user_required
def user():
    return render_template("user.html", username=session["username"])


@app.route("/admin")
@admin_required
def admin():
    return render_template("admin.html", username=session["username"])


@app.route("/admin/reset_password", methods=["GET", "POST"])
@admin_required
def reset_password():
    db = get_db()
    users = db.execute("SELECT id, username FROM users WHERE is_admin = 0 ORDER BY username").fetchall()

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")
        errors = []

        if not password:
            errors.append("New password is required.")
        elif len(password) < 6:
            errors.append("New password must be at least 6 characters long.")

        if password != confirm_password:
            errors.append("New password and confirmation do not match.")

        target_user = db.execute(
            "SELECT id FROM users WHERE username = ? AND is_admin = 0",
            (username,),
        ).fetchone()

        if not target_user:
            errors.append("User not found.")

        if not errors:
            db.execute(
                "UPDATE users SET password_hash = ? WHERE id = ?",
                (generate_password_hash(password), target_user["id"]),
            )
            db.commit()
            users = db.execute("SELECT id, username FROM users WHERE is_admin = 0 ORDER BY username").fetchall()
            return render_template(
                "admin_reset.html",
                users=users,
                success=f"Password for {username} has been reset.",
                username=username,
            )

        return render_template("admin_reset.html", users=users, errors=errors, username=username)

    return render_template("admin_reset.html", users=users)


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=False)
