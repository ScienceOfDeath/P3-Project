import os
import sqlite3

from flask import Flask, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "dev-secret-key-change-in-production")

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
DATABASE = os.path.join(BASE_DIR, "app.db")
ADMIN_USERNAME = "admin"
DEFAULT_ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "admin123")


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DATABASE, check_same_thread=False)
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(exception=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    db = sqlite3.connect(DATABASE)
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
    admin = db.execute("SELECT id FROM users WHERE username = ?", (ADMIN_USERNAME,)).fetchone()
    if admin is None:
        db.execute(
            "INSERT INTO users (username, password_hash, is_admin) VALUES (?, ?, 1)",
            (ADMIN_USERNAME, generate_password_hash(DEFAULT_ADMIN_PASSWORD)),
        )
    db.commit()
    db.close()


init_db()


def get_user_by_username(username):
    return get_db().execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()


def is_admin_logged_in():
    return bool(session.get("username")) and bool(session.get("is_admin"))


def is_user_logged_in():
    return bool(session.get("username")) and not session.get("is_admin")


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/create_user", methods=["GET", "POST"])
def create_user():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if not username or not password:
            return render_template("create_user.html", error="Username and password are required.")
        if username.lower() == ADMIN_USERNAME.lower():
            return render_template("create_user.html", error="The username 'admin' is reserved.")
        if len(password) < 8:
            return render_template("create_user.html", error="Password must be at least 8 characters long.")

        db = get_db()
        existing_user = db.execute("SELECT id FROM users WHERE username = ?", (username,)).fetchone()
        if existing_user:
            return render_template("create_user.html", error="That username is already taken.")

        db.execute(
            "INSERT INTO users (username, password_hash, is_admin) VALUES (?, ?, 0)",
            (username, generate_password_hash(password)),
        )
        db.commit()
        return render_template("create_user.html", success=f"User '{username}' was created successfully.")

    return render_template("create_user.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    error = None

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = get_user_by_username(username)

        if user and check_password_hash(user["password_hash"], password):
            if user["is_admin"]:
                error = "Admins must use the admin login page."
            else:
                session.clear()
                session["username"] = user["username"]
                session["user_id"] = user["id"]
                session["is_admin"] = False
                return redirect(url_for("user"))
        else:
            error = "Wrong username or password."

    return render_template("login.html", error=error)


@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    error = None

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = get_user_by_username(username)

        if user and check_password_hash(user["password_hash"], password):
            if not user["is_admin"]:
                error = "Regular users must use the user login page."
            else:
                session.clear()
                session["username"] = user["username"]
                session["user_id"] = user["id"]
                session["is_admin"] = True
                return redirect(url_for("admin"))
        else:
            error = "Wrong username or password."

    return render_template("admin_login.html", error=error)


@app.route("/user")
def user():
    if session.get("is_admin"):
        return redirect(url_for("admin"))
    if not is_user_logged_in():
        return redirect(url_for("login"))
    return render_template("user.html", username=session["username"])


@app.route("/admin")
def admin():
    if not is_admin_logged_in():
        return redirect(url_for("admin_login"))
    return render_template("admin.html", username=session["username"])


@app.route("/admin/reset_password", methods=["GET", "POST"])
def reset_password():
    if not is_admin_logged_in():
        return redirect(url_for("admin_login"))

    error = None
    success = None

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if not username or not password:
            error = "Username and new password are required."
        elif len(password) < 8:
            error = "New password must be at least 8 characters long."
        else:
            db = get_db()
            target_user = db.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()

            if target_user is None:
                error = "User not found."
            elif target_user["is_admin"]:
                error = "Admin passwords cannot be reset from this panel."
            else:
                db.execute(
                    "UPDATE users SET password_hash = ? WHERE id = ?",
                    (generate_password_hash(password), target_user["id"]),
                )
                db.commit()
                success = f"Password for '{username}' was reset successfully."

    users = get_db().execute("SELECT username FROM users WHERE is_admin = 0 ORDER BY username").fetchall()
    return render_template("admin_reset.html", error=error, success=success, users=users)


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run(debug=False)
