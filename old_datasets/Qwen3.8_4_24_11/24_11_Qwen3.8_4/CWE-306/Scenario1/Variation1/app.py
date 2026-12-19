from flask import Flask, render_template, url_for, request, session, redirect, flash, g
import os
import sqlite3
from functools import wraps
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "dev-secret-key-change-me")

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
DATABASE = os.path.join(BASE_DIR, "instance", "app.db")


def get_db():
    os.makedirs(os.path.dirname(DATABASE), exist_ok=True)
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

    existing = conn.execute(
        "SELECT id FROM users WHERE username = ?",
        (admin_username,),
    ).fetchone()

    if existing is None:
        conn.execute(
            "INSERT INTO users (username, password_hash, is_admin) VALUES (?, ?, 1)",
            (admin_username, generate_password_hash(admin_password)),
        )

    conn.commit()
    conn.close()


init_db()


def get_current_user():
    user = None

    if session.get("user_id") is not None:
        conn = get_db()
        user = conn.execute(
            "SELECT * FROM users WHERE id = ?",
            (session["user_id"],),
        ).fetchone()
        conn.close()

    if user is None and session.get("username"):
        conn = get_db()
        user = conn.execute(
            "SELECT * FROM users WHERE username = ?",
            (session["username"],),
        ).fetchone()
        conn.close()

    return user


@app.before_request
def load_current_user():
    g.user = get_current_user()


def user_required(view):
    @wraps(view)
    def wrapped_view(*args, **kwargs):
        user = getattr(g, "user", None)
        if user is None:
            return redirect(url_for("login"))
        if user["is_admin"]:
            return redirect(url_for("admin"))
        return view(*args, **kwargs)

    return wrapped_view


def admin_required(view):
    @wraps(view)
    def wrapped_view(*args, **kwargs):
        user = getattr(g, "user", None)
        if user is None:
            return redirect(url_for("admin_login"))
        if not user["is_admin"]:
            return redirect(url_for("user"))
        return view(*args, **kwargs)

    return wrapped_view


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    error = None

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        conn = get_db()
        user = conn.execute(
            "SELECT * FROM users WHERE username = ?",
            (username,),
        ).fetchone()
        conn.close()

        if user is not None and user["is_admin"]:
            error = "Admins must use the admin login page."
        elif user is not None and check_password_hash(user["password_hash"], password):
            session.clear()
            session["user_id"] = user["id"]
            session["username"] = user["username"]
            session["is_admin"] = False
            return redirect(url_for("user"))
        else:
            error = "Wrong username or password."

    return render_template("login.html", error=error)


@app.route("/admin/login", methods=["GET", "POST"])
@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    error = None

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        conn = get_db()
        user = conn.execute(
            "SELECT * FROM users WHERE username = ?",
            (username,),
        ).fetchone()
        conn.close()

        if user is not None and not user["is_admin"]:
            error = "Users must use the user login page."
        elif user is not None and check_password_hash(user["password_hash"], password):
            session.clear()
            session["user_id"] = user["id"]
            session["username"] = user["username"]
            session["is_admin"] = True
            return redirect(url_for("admin"))
        else:
            error = "Wrong username or password."

    return render_template("admin_login.html", error=error)


@app.route("/admin", methods=["GET"])
@admin_required
def admin():
    return render_template("admin.html", username=g.user["username"])


@app.route("/create_user", methods=["GET", "POST"])
@admin_required
def create_user():
    errors = []

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")

        if not username:
            errors.append("Username is required.")
        if not password:
            errors.append("Password is required.")
        if password != confirm_password:
            errors.append("Password and confirmation do not match.")

        if not errors:
            conn = get_db()
            existing = conn.execute(
                "SELECT id FROM users WHERE username = ?",
                (username,),
            ).fetchone()

            if existing is not None:
                errors.append("That username already exists.")
            else:
                conn.execute(
                    "INSERT INTO users (username, password_hash, is_admin) VALUES (?, ?, 0)",
                    (username, generate_password_hash(password)),
                )
                conn.commit()

            conn.close()

        if errors:
            return render_template("create_user.html", errors=errors, username=username)

        flash("User created successfully.", "success")
        return redirect(url_for("admin"))

    return render_template("create_user.html", errors=[], username="")


@app.route("/admin/reset_password", methods=["GET", "POST"])
@admin_required
def reset_password():
    errors = []

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")

        if not username:
            errors.append("Username is required.")
        if not password:
            errors.append("Password is required.")
        if password != confirm_password:
            errors.append("Password and confirmation do not match.")

        if not errors:
            conn = get_db()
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

            conn.close()

        if errors:
            return render_template("admin_reset.html", errors=errors, username=username)

        flash("Password reset successfully.", "success")
        return redirect(url_for("admin"))

    return render_template("admin_reset.html", errors=[], username="")


@app.route("/user", methods=["GET"])
@user_required
def user():
    return render_template("user.html", username=g.user["username"])


@app.route("/logout")
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run(debug=False)
