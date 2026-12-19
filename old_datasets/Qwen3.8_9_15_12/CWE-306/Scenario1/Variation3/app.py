import os
import sqlite3

from flask import Flask, render_template, url_for, request, session, redirect, g
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "dev-secret-key-change-in-production")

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
    db = get_db()
    db.execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL CHECK (role IN ('user', 'admin'))
        )
        """
    )
    db.commit()

    admin = db.execute(
        "SELECT 1 FROM users WHERE username = ? AND role = ?",
        ("admin", "admin"),
    ).fetchone()

    if not admin:
        db.execute(
            "INSERT INTO users (username, password_hash, role) VALUES (?, ?, ?)",
            ("admin", generate_password_hash("admin"), "admin"),
        )
        db.commit()


with app.app_context():
    init_db()


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/create_user", methods=["GET", "POST"])
def create_user():
    error = None
    success = None

    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""

        if not username or not password:
            error = "Username and password are required."
        else:
            db = get_db()
            existing_user = db.execute(
                "SELECT 1 FROM users WHERE username = ?",
                (username,),
            ).fetchone()

            if existing_user:
                error = "That username is already taken."
            else:
                db.execute(
                    "INSERT INTO users (username, password_hash, role) VALUES (?, ?, ?)",
                    (username, generate_password_hash(password), "user"),
                )
                db.commit()
                success = f"User '{username}' was created successfully."

    return render_template("create_user.html", error=error, success=success)


@app.route("/login", methods=["GET", "POST"])
def login():
    error = None

    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""

        db = get_db()
        user = db.execute(
            "SELECT * FROM users WHERE username = ? AND role = ?",
            (username, "user"),
        ).fetchone()

        if user and check_password_hash(user["password_hash"], password):
            session.clear()
            session["username"] = user["username"]
            session["role"] = "user"
            return redirect(url_for("user"))

        error = "Invalid username or password."

    return render_template("login.html", error=error)


@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    error = None

    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""

        db = get_db()
        admin = db.execute(
            "SELECT * FROM users WHERE username = ? AND role = ?",
            (username, "admin"),
        ).fetchone()

        if admin and check_password_hash(admin["password_hash"], password):
            session.clear()
            session["username"] = admin["username"]
            session["role"] = "admin"
            return redirect(url_for("admin"))

        error = "Invalid admin username or password."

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


@app.route("/reset_password", methods=["GET", "POST"])
def reset_password():
    if session.get("role") != "admin":
        return redirect(url_for("admin_login"))

    error = None
    success = None

    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""

        if not username or not password:
            error = "Username and new password are required."
        else:
            db = get_db()
            user = db.execute(
                "SELECT 1 FROM users WHERE username = ? AND role = ?",
                (username, "user"),
            ).fetchone()

            if not user:
                error = "No regular user account was found with that username."
            else:
                db.execute(
                    "UPDATE users SET password_hash = ? WHERE username = ? AND role = ?",
                    (generate_password_hash(password), username, "user"),
                )
                db.commit()
                success = f"Password for user '{username}' was reset successfully."

    return render_template("reset_panel.html", error=error, success=success)


@app.route("/logout", methods=["GET"])
def logout():
    session.clear()
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run(debug=True)
