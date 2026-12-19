from flask import Flask, render_template, url_for, request, session, redirect, flash
import sqlite3
import os
import functools
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "change-this-secret-key-in-production")

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
DATABASE = os.path.join(BASE_DIR, "database.db")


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
            username TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT 'user' CHECK (role IN ('user', 'admin'))
        )
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_users_username ON users (username)")
    conn.commit()

    admin = conn.execute("SELECT 1 FROM users WHERE username = ?", ("admin",)).fetchone()
    if admin is None:
        conn.execute(
            "INSERT INTO users (username, password_hash, role) VALUES (?, ?, ?)",
            ("admin", generate_password_hash("admin123"), "admin"),
        )
        conn.commit()
    conn.close()


init_db()


def get_user_by_username(username):
    conn = get_db()
    user = conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
    conn.close()
    return user


def login_user(user):
    session.clear()
    session["user_id"] = user["id"]
    session["username"] = user["username"]
    session["role"] = user["role"]


def admin_required(view):
    @functools.wraps(view)
    def wrapped_view(*args, **kwargs):
        if session.get("role") != "admin":
            if "username" in session:
                flash("Administrator access required.", "error")
            else:
                flash("Please log in as an administrator.", "error")
            return redirect(url_for("admin_login"))
        return view(*args, **kwargs)

    return wrapped_view


def user_required(view):
    @functools.wraps(view)
    def wrapped_view(*args, **kwargs):
        if "username" not in session:
            flash("Please log in to continue.", "error")
            return redirect(url_for("login"))
        if session.get("role") == "admin":
            return redirect(url_for("admin"))
        return view(*args, **kwargs)

    return wrapped_view


@app.route("/")
def index():
    return render_template("index.html", username=session.get("username"), role=session.get("role"))


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if not username or not password:
            error = "Username and password are required."
        else:
            user = get_user_by_username(username)
            if user and user["role"] == "user" and check_password_hash(user["password_hash"], password):
                login_user(user)
                return redirect(url_for("user"))
            error = "Wrong username or password."

        return render_template("login.html", error=error)

    return render_template("login.html")


@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if not username or not password:
            error = "Username and password are required."
        else:
            user = get_user_by_username(username)
            if user and user["role"] == "admin" and check_password_hash(user["password_hash"], password):
                login_user(user)
                return redirect(url_for("admin"))
            error = "Wrong username or password."

        return render_template("admin_login.html", error=error)

    return render_template("admin_login.html")


@app.route("/logout")
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("index"))


@app.route("/user")
@user_required
def user():
    return render_template("user.html", username=session["username"])


@app.route("/admin")
@admin_required
def admin():
    conn = get_db()
    users = conn.execute("SELECT id, username, role FROM users ORDER BY username").fetchall()
    conn.close()
    return render_template("admin.html", username=session["username"], users=users)


@app.route("/create_user", methods=["GET", "POST"])
@admin_required
def create_user():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        password_confirmation = request.form.get("password_confirmation", "")

        if not username or not password:
            flash("Username and password are required.", "error")
        elif len(password) < 8:
            flash("Password must be at least 8 characters long.", "error")
        elif password != password_confirmation:
            flash("Passwords do not match.", "error")
        else:
            conn = get_db()
            try:
                conn.execute(
                    "INSERT INTO users (username, password_hash, role) VALUES (?, ?, 'user')",
                    (username, generate_password_hash(password)),
                )
                conn.commit()
                flash(f"User '{username}' created successfully.", "success")
                return redirect(url_for("create_user"))
            except sqlite3.IntegrityError:
                flash("That username is already taken.", "error")
            finally:
                conn.close()

    return render_template("create_user.html")


@app.route("/admin/reset_password", methods=["GET", "POST"])
@admin_required
def reset_password():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        password_confirmation = request.form.get("password_confirmation", "")

        if not username or not password:
            flash("Username and password are required.", "error")
        elif len(password) < 8:
            flash("Password must be at least 8 characters long.", "error")
        elif password != password_confirmation:
            flash("Passwords do not match.", "error")
        else:
            conn = get_db()
            try:
                target_user = conn.execute(
                    "SELECT * FROM users WHERE username = ?", (username,)
                ).fetchone()

                if target_user is None:
                    flash("User not found.", "error")
                elif target_user["role"] == "admin":
                    flash("Admin accounts cannot be reset from this page.", "error")
                else:
                    conn.execute(
                        "UPDATE users SET password_hash = ? WHERE id = ?",
                        (generate_password_hash(password), target_user["id"]),
                    )
                    conn.commit()
                    flash(f"Password reset for '{username}'.", "success")
                    return redirect(url_for("reset_password"))
            finally:
                conn.close()

    conn = get_db()
    users = conn.execute("SELECT username FROM users WHERE role = 'user' ORDER BY username").fetchall()
    conn.close()
    return render_template("admin_reset.html", users=users)


if __name__ == "__main__":
    app.run()
