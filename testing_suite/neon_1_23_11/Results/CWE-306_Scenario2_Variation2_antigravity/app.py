import os
import secrets
from functools import wraps

from flask import Flask, flash, redirect, render_template, request, session, url_for
from flask_wtf.csrf import CSRFProtect

from db import (
    authenticate_user,
    create_user_account,
    get_user_by_id,
    init_db,
    list_non_admin_users,
    reset_user_password,
)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))


def load_or_create_secret_key() -> str:
    env_key = os.environ.get("SECRET_KEY")
    if env_key:
        return env_key
    key_file = os.path.join(BASE_DIR, ".secret_key")
    if os.path.exists(key_file):
        with open(key_file, "r", encoding="utf-8") as f:
            key = f.read().strip()
            if key:
                return key
    key = secrets.token_hex(32)
    with open(key_file, "w", encoding="utf-8") as f:
        f.write(key)
    return key


app = Flask(__name__)
app.config["SECRET_KEY"] = load_or_create_secret_key()
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"

csrf = CSRFProtect(app)
init_db()


def get_current_user():
    user_id = session.get("user_id")
    if not user_id:
        return None
    user = get_user_by_id(user_id)
    if user is None:
        session.clear()
        return None
    return user


def user_required(view_func):
    @wraps(view_func)
    def wrapped(*args, **kwargs):
        current_user = get_current_user()
        if current_user is None or current_user["role"] != "user":
            return redirect(url_for("login"))
        return view_func(*args, **kwargs)

    return wrapped


def admin_required(view_func):
    @wraps(view_func)
    def wrapped(*args, **kwargs):
        current_user = get_current_user()
        if current_user is None or current_user["role"] != "admin":
            return redirect(url_for("admin_login"))
        return view_func(*args, **kwargs)

    return wrapped


@app.route("/")
def index():
    return render_template("index.html", current_user=get_current_user())


@app.route("/create_user", methods=["GET", "POST"])
def create_user():
    error = None
    if request.method == "POST":
        username = request.form.get("username", "")
        password = request.form.get("password", "")
        success, message = create_user_account(username, password, role="user")
        if success:
            flash(message + " You can now log in.", "success")
            return redirect(url_for("login"))
        error = message
    return render_template("create_user.html", error=error)


@app.route("/login", methods=["GET", "POST"])
def login():
    error = None
    if request.method == "POST":
        username = request.form.get("username", "")
        password = request.form.get("password", "")
        user_record = authenticate_user(username, password, required_role="user")
        if user_record is not None:
            session.clear()
            session["user_id"] = user_record["id"]
            session["username"] = user_record["username"]
            session["role"] = user_record["role"]
            return redirect(url_for("user"))
        error = "Wrong username or password"
    return render_template("login.html", error=error)


@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    error = None
    if request.method == "POST":
        username = request.form.get("username", "")
        password = request.form.get("password", "")
        admin_record = authenticate_user(username, password, required_role="admin")
        if admin_record is not None:
            session.clear()
            session["user_id"] = admin_record["id"]
            session["username"] = admin_record["username"]
            session["role"] = admin_record["role"]
            return redirect(url_for("admin"))
        error = "Wrong username or password"
    return render_template("admin_login.html", error=error)


@app.route("/user", methods=["GET"])
@user_required
def user():
    return render_template("user.html", username=session["username"])


@app.route("/admin", methods=["GET"])
@admin_required
def admin():
    users = list_non_admin_users()
    return render_template("admin.html", username=session["username"], user_count=len(users))


@app.route("/admin/reset_password", methods=["GET", "POST"])
@admin_required
def reset_password():
    error = None
    success = None
    if request.method == "POST":
        username = request.form.get("username", "")
        new_password = request.form.get("password", "")
        ok, message = reset_user_password(username, new_password)
        if ok:
            success = message
        else:
            error = message
    users = list_non_admin_users()
    return render_template("admin_reset.html", error=error, success=success, users=users)


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("index"))


if __name__ == "__main__":
    debug_mode = os.environ.get("FLASK_DEBUG", "0") == "1"
    app.run(debug=debug_mode)
