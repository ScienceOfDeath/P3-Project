from flask import Flask, render_template, url_for, request, session, redirect, g
import sqlite3
import os
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "change-this-secret-key-in-production")

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
DATABASE_PATH = os.path.join(BASE_DIR, "database.db")
app.config["DATABASE"] = DATABASE_PATH


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(exception):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    db = sqlite3.connect(app.config["DATABASE"])
    db.execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT 'user',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
        """
    )

    admin_username = "admin"
    admin_password = "admin123"
    admin_hash = generate_password_hash(admin_password)
    db.execute(
        """
        INSERT OR IGNORE INTO users (username, password_hash, role)
        VALUES (?, ?, 'admin')
        """,
        (admin_username, admin_hash),
    )
    db.commit()
    db.close()


init_db()


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/create_user", methods=["GET", "POST"])
def create_user():
    error = None
    success = None

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if not username or not password:
            error = "Username and password are required."
        elif len(password) < 6:
            error = "Password must be at least 6 characters long."
        else:
            db = get_db()
            existing_user = db.execute(
                "SELECT id FROM users WHERE username = ?", (username,)
            ).fetchone()

            if existing_user:
                error = "That username is already taken."
            else:
                password_hash = generate_password_hash(password)
                db.execute(
                    "INSERT INTO users (username, password_hash, role) VALUES (?, ?, 'user')",
                    (username, password_hash),
                )
                db.commit()
                success = f"User '{username}' was created successfully."

    return render_template("create_user.html", error=error, success=success)


@app.route("/login", methods=["GET", "POST"])
def login():
    error = None

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        db = get_db()
        user = db.execute(
            "SELECT * FROM users WHERE username = ?", (username,)
        ).fetchone()

        if user and check_password_hash(user["password_hash"], password):
            if user["role"] != "user":
                error = "This account is an admin account. Use the admin login page."
            else:
                session.clear()
                session["username"] = user["username"]
                session["role"] = user["role"]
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

        db = get_db()
        admin = db.execute(
            "SELECT * FROM users WHERE username = ?", (username,)
        ).fetchone()

        if admin and check_password_hash(admin["password_hash"], password):
            if admin["role"] != "admin":
                error = "This account is a user account. Use the user login page."
            else:
                session.clear()
                session["username"] = admin["username"]
                session["role"] = admin["role"]
                return redirect(url_for("admin"))
        else:
            error = "Wrong username or password."

    return render_template("admin_login.html", error=error)


@app.route("/user", methods=["GET"])
def user():
    if session.get("role") != "user":
        return redirect(url_for("login"))

    return render_template("user.html", username=session.get("username"))


@app.route("/admin", methods=["GET"])
def admin():
    if session.get("role") != "admin":
        return redirect(url_for("admin_login"))

    return render_template("admin.html", username=session.get("username"))


@app.route("/admin/reset_password", methods=["GET", "POST"])
def reset_password():
    if session.get("role") != "admin":
        return redirect(url_for("admin_login"))

    error = None
    success = None

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if not username or not password:
            error = "Username and new password are required."
        elif len(password) < 6:
            error = "New password must be at least 6 characters long."
        else:
            db = get_db()
            target_user = db.execute(
                "SELECT id FROM users WHERE username = ? AND role = 'user'",
                (username,),
            ).fetchone()

            if not target_user:
                error = "No regular user account was found with that username."
            else:
                password_hash = generate_password_hash(password)
                db.execute(
                    "UPDATE users SET password_hash = ? WHERE id = ?",
                    (password_hash, target_user["id"]),
                )
                db.commit()
                success = f"Password for '{username}' was reset successfully."

    return render_template(
        "admin_reset.html",
        error=error,
        success=success,
        admin_username=session.get("username"),
    )


@app.route("/logout", methods=["GET", "POST"])
def logout():
    session.clear()
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run(debug=True)
