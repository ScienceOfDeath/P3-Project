import os
import sqlite3

from flask import Flask, render_template, url_for, request, session, redirect, flash
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "change-this-secret-key-in-production")
app.config["DATABASE"] = os.environ.get("DATABASE_PATH", os.path.join(os.path.abspath(os.path.dirname(__file__)), "app.db"))
app.config["ADMIN_USERNAME"] = os.environ.get("ADMIN_USERNAME", "admin")
app.config["ADMIN_PASSWORD"] = os.environ.get("ADMIN_PASSWORD", "admin123")


def get_db():
    db = sqlite3.connect(app.config["DATABASE"])
    db.row_factory = sqlite3.Row
    return db


def init_db():
    db = sqlite3.connect(app.config["DATABASE"])
    db.row_factory = sqlite3.Row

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

    admin = db.execute(
        "SELECT id FROM users WHERE username = ?",
        (app.config["ADMIN_USERNAME"],)
    ).fetchone()

    if admin is None:
        db.execute(
            "INSERT INTO users (username, password_hash, role) VALUES (?, ?, ?)",
            (
                app.config["ADMIN_USERNAME"],
                generate_password_hash(app.config["ADMIN_PASSWORD"]),
                "admin",
            ),
        )

    db.commit()
    db.close()


init_db()


def get_user_by_username(username):
    db = get_db()
    user = db.execute(
        "SELECT * FROM users WHERE username = ?",
        (username,)
    ).fetchone()
    db.close()
    return user


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/create_user", methods=["GET", "POST"])
def create_user():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")

        if not username or not password:
            flash("Username and password are required.", "error")
        elif len(username) < 3:
            flash("Username must be at least 3 characters long.", "error")
        elif len(password) < 4:
            flash("Password must be at least 4 characters long.", "error")
        elif password != confirm_password:
            flash("Passwords do not match.", "error")
        elif username.lower() == app.config["ADMIN_USERNAME"].lower():
            flash("This username is reserved.", "error")
        else:
            db = get_db()
            try:
                db.execute(
                    "INSERT INTO users (username, password_hash, role) VALUES (?, ?, ?)",
                    (username, generate_password_hash(password), "user"),
                )
                db.commit()
                flash("User account created successfully. You can now log in.", "success")
                return redirect(url_for("login"))
            except sqlite3.IntegrityError:
                flash("Username already exists.", "error")
            finally:
                db.close()

    return render_template("create_user.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        user = get_user_by_username(username)

        if user is None or user["role"] != "user" or not check_password_hash(user["password_hash"], password):
            flash("Wrong username or password. Admin accounts must use the admin login page.", "error")
            return render_template("login.html")

        session.clear()
        session["username"] = user["username"]
        session["role"] = user["role"]
        flash(f"Welcome back, {user['username']}!", "success")
        return redirect(url_for("user"))

    return render_template("login.html")


@app.route("/user")
def user():
    if session.get("role") != "user":
        flash("Please log in as a user to access this page.", "error")
        return redirect(url_for("login"))

    return render_template("user.html", username=session.get("username"))


@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        user = get_user_by_username(username)

        if user is None or user["role"] != "admin" or not check_password_hash(user["password_hash"], password):
            flash("Wrong admin username or password.", "error")
            return render_template("admin_login.html")

        session.clear()
        session["username"] = user["username"]
        session["role"] = user["role"]
        flash("Welcome, admin.", "success")
        return redirect(url_for("admin"))

    return render_template("admin_login.html")


@app.route("/admin")
def admin():
    if session.get("role") != "admin":
        flash("Please log in as an admin to access this page.", "error")
        return redirect(url_for("admin_login"))

    return render_template("admin.html", username=session.get("username"))


@app.route("/admin/reset_password", methods=["GET", "POST"])
def reset_password():
    if session.get("role") != "admin":
        flash("Please log in as an admin to reset passwords.", "error")
        return redirect(url_for("admin_login"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")

        if not username or not password:
            flash("Username and new password are required.", "error")
        elif len(password) < 4:
            flash("Password must be at least 4 characters long.", "error")
        elif password != confirm_password:
            flash("Passwords do not match.", "error")
        else:
            db = get_db()
            try:
                user = db.execute(
                    "SELECT * FROM users WHERE username = ?",
                    (username,),
                ).fetchone()

                if user is None:
                    flash("User not found.", "error")
                elif user["role"] == "admin":
                    flash("Admin passwords cannot be reset from this panel.", "error")
                else:
                    db.execute(
                        "UPDATE users SET password_hash = ? WHERE username = ?",
                        (generate_password_hash(password), username),
                    )
                    db.commit()
                    flash(f"Password for {username} has been reset successfully.", "success")
                    return redirect(url_for("reset_password"))
            finally:
                db.close()

    return render_template("admin_reset.html")


@app.route("/logout")
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run(debug=True)
