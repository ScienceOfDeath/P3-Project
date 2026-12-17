from flask import Flask, render_template, url_for, request, session, redirect
from functools import wraps
from werkzeug.security import check_password_hash
import os

import database

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "change-this-secret-key")

database.init_db()


def login_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if "username" not in session:
            return redirect(url_for("login"))
        return f(*args, **kwargs)
    return wrapper


def admin_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if "username" not in session or session.get("role") != "admin":
            return redirect(url_for("admin_login"))
        return f(*args, **kwargs)
    return wrapper


def authenticate(username, password):
    user = database.get_user(username)
    if user is None:
        return None
    if not check_password_hash(user["password_hash"], password):
        return None
    return user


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
        elif database.user_exists(username):
            error = "Username already exists."
        else:
            database.create_user(username, password)
            success = f"User '{username}' created successfully."

    return render_template("create_user.html", error=error, success=success)


@app.route("/login", methods=["GET", "POST"])
def login():
    error = None

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        user = authenticate(username, password)
        if user is not None:
            session.clear()
            session["username"] = user["username"]
            session["role"] = user["role"]
            return redirect(url_for("user"))

        error = "Wrong username or password"

    return render_template("login.html", error=error)


@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    error = None

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        user = authenticate(username, password)
        if user is not None:
            session.clear()
            session["username"] = user["username"]
            session["role"] = user["role"]
            return redirect(url_for("admin"))

        error = "Wrong username or password"

    return render_template("admin_login.html", error=error)


@app.route("/user", methods=["GET"])
@login_required
def user():
    return render_template("user.html", username=session["username"])


@app.route("/admin", methods=["GET"])
@admin_required
def admin():
    return render_template("admin.html", username=session["username"])


@app.route("/admin/reset_password", methods=["GET", "POST"])
@admin_required
def reset_password():
    error = None
    success = None

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if not username or not password:
            error = "Username and password are required."
        elif not database.user_exists(username):
            error = "User not found."
        else:
            database.reset_password(username, password)
            success = f"Password for '{username}' has been reset."

    return render_template("admin_reset.html", error=error, success=success)


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run()
