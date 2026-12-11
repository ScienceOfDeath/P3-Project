import os
import re
import secrets
from functools import wraps

from flask import Flask, render_template, url_for, request, session, redirect, flash
from flask_wtf.csrf import CSRFProtect, CSRFError

import db

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
SECRET_KEY_FILE = os.path.join(BASE_DIR, ".secret_key")
USERNAME_PATTERN = re.compile(r"^[A-Za-z0-9_.-]{3,32}$")
MIN_PASSWORD_LENGTH = 6


def _load_or_create_secret_key() -> str:
    env_key = os.environ.get("SECRET_KEY")
    if env_key:
        return env_key
    if os.path.exists(SECRET_KEY_FILE):
        with open(SECRET_KEY_FILE, "r", encoding="utf-8") as f:
            key = f.read().strip()
            if key:
                return key
    key = secrets.token_hex(32)
    with open(SECRET_KEY_FILE, "w", encoding="utf-8") as f:
        f.write(key)
    return key


def create_app(test_config: dict | None = None) -> Flask:
    app = Flask(__name__)
    app.config.update(
        SECRET_KEY=_load_or_create_secret_key(),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        DATABASE_PATH=db.get_db_path(),
    )
    if test_config:
        app.config.update(test_config)

    CSRFProtect(app)

    db_path = app.config["DATABASE_PATH"]
    db.init_db(db_path)

    def login_required(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if "username" not in session or session.get("role") != "user":
                return redirect(url_for("login"))
            return view(*args, **kwargs)
        return wrapped

    def admin_required(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if "username" not in session or session.get("role") != "admin":
                return redirect(url_for("admin_login"))
            return view(*args, **kwargs)
        return wrapped

    @app.errorhandler(CSRFError)
    def handle_csrf_error(e):
        return render_template("index.html", error="Session expired or invalid CSRF token. Please try again."), 400

    @app.route("/")
    def index():
        return render_template("index.html")

    @app.route("/create_user", methods=["POST", "GET"])
    def create_user():
        if request.method == "POST":
            username = (request.form.get("username") or "").strip()
            password = request.form.get("password") or ""

            if not USERNAME_PATTERN.match(username):
                return render_template(
                    "create_user.html",
                    error="Username must be 3-32 characters and contain only letters, numbers, '.', '_', or '-'.",
                    username=username,
                ), 400

            if len(password) < MIN_PASSWORD_LENGTH:
                return render_template(
                    "create_user.html",
                    error=f"Password must be at least {MIN_PASSWORD_LENGTH} characters long.",
                    username=username,
                ), 400

            created, message = db.create_user(username, password, role="user", db_path=db_path)
            if not created:
                return render_template("create_user.html", error=message, username=username), 409

            return render_template("create_user.html", success=message)

        return render_template("create_user.html")

    @app.route("/login", methods=["POST", "GET"])
    def login():
        if session.get("role") == "user":
            return redirect(url_for("user"))

        if request.method == "POST":
            username = (request.form.get("username") or "").strip()
            password = request.form.get("password") or ""
            account = db.verify_credentials(username, password, required_role="user", db_path=db_path)
            if account is not None:
                session.clear()
                session["user_id"] = account["id"]
                session["username"] = account["username"]
                session["role"] = account["role"]
                return redirect(url_for("user"))
            return render_template("login.html", error="Wrong username or password"), 401

        return render_template("login.html")

    @app.route("/admin_login", methods=["POST", "GET"])
    def admin_login():
        if session.get("role") == "admin":
            return redirect(url_for("admin"))

        if request.method == "POST":
            username = (request.form.get("username") or "").strip()
            password = request.form.get("password") or ""
            account = db.verify_credentials(username, password, required_role="admin", db_path=db_path)
            if account is not None:
                session.clear()
                session["user_id"] = account["id"]
                session["username"] = account["username"]
                session["role"] = account["role"]
                return redirect(url_for("admin"))
            return render_template("admin_login.html", error="Wrong username or password"), 401

        return render_template("admin_login.html")

    @app.route("/user", methods=["GET"])
    @login_required
    def user():
        account = db.get_user_by_username(session["username"], db_path=db_path)
        if account is None:
            session.clear()
            return redirect(url_for("login"))
        return render_template("user.html", username=account["username"], created_at=account["created_at"])

    @app.route("/admin", methods=["GET"])
    @admin_required
    def admin():
        users = db.list_users(role="user", db_path=db_path)
        return render_template("admin.html", username=session["username"], users=users)

    @app.route("/admin/reset_password", methods=["POST", "GET"])
    @admin_required
    def reset_password():
        users = db.list_users(role="user", db_path=db_path)
        if request.method == "POST":
            target_username = (request.form.get("username") or "").strip()
            new_password = request.form.get("password") or ""

            if not target_username:
                return render_template(
                    "admin_reset.html",
                    users=users,
                    error="Please enter a username.",
                ), 400

            if len(new_password) < MIN_PASSWORD_LENGTH:
                return render_template(
                    "admin_reset.html",
                    users=users,
                    selected_username=target_username,
                    error=f"New password must be at least {MIN_PASSWORD_LENGTH} characters long.",
                ), 400

            ok, message = db.reset_user_password(target_username, new_password, db_path=db_path)
            if not ok:
                return render_template(
                    "admin_reset.html",
                    users=users,
                    selected_username=target_username,
                    error=message,
                ), 404

            return render_template("admin_reset.html", users=users, success=message)

        selected_username = request.args.get("username", "")
        return render_template("admin_reset.html", users=users, selected_username=selected_username)

    @app.route("/logout", methods=["POST"])
    def logout():
        session.clear()
        flash("You have been logged out.")
        return redirect(url_for("index"))

    return app


app = create_app()

if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG", "0") == "1")
