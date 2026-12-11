import os
import re
import secrets
from datetime import timedelta
from functools import wraps

from flask import Flask, flash, redirect, render_template, request, session, url_for
from flask_wtf.csrf import CSRFProtect

import db

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
SECRET_KEY_FILE = os.path.join(BASE_DIR, ".secret_key")
USERNAME_PATTERN = re.compile(r"^[A-Za-z0-9_.-]{3,50}$")
MIN_PASSWORD_LENGTH = 6


def _load_secret_key() -> str:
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


def create_app(db_path: str | None = None, testing: bool = False) -> Flask:
    app = Flask(__name__)
    app.config["SECRET_KEY"] = _load_secret_key()
    app.config["SESSION_COOKIE_HTTPONLY"] = True
    app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
    app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(minutes=30)
    app.config["DATABASE_PATH"] = db_path or db.get_db_path()
    if testing:
        app.config["TESTING"] = True

    CSRFProtect(app)
    db.init_db(app.config["DATABASE_PATH"])

    def _db_path() -> str:
        return app.config["DATABASE_PATH"]

    def _validate_credentials(username: str, password: str) -> str | None:
        if not username or not password:
            return "Username and password are required."
        if not USERNAME_PATTERN.match(username):
            return "Username must be 3-50 characters and contain only letters, numbers, '.', '_', or '-'."
        if len(password) < MIN_PASSWORD_LENGTH:
            return f"Password must be at least {MIN_PASSWORD_LENGTH} characters long."
        return None

    def user_required(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            username = session.get("username")
            role = session.get("role")
            if not username or role != "user":
                return redirect(url_for("login"))
            account = db.get_user_by_username(username, db_path=_db_path())
            if account is None or account["role"] != "user":
                session.clear()
                return redirect(url_for("login"))
            return view(*args, **kwargs)

        return wrapped

    def admin_required(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            username = session.get("username")
            role = session.get("role")
            if not username or role != "admin":
                return redirect(url_for("admin_login"))
            account = db.get_user_by_username(username, db_path=_db_path())
            if account is None or account["role"] != "admin":
                session.clear()
                return redirect(url_for("admin_login"))
            return view(*args, **kwargs)

        return wrapped

    @app.after_request
    def add_security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        if session.get("username"):
            response.headers["Cache-Control"] = "no-store"
        return response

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
            error = _validate_credentials(username, password)
            if error is None:
                if db.create_user(username, password, role="user", db_path=_db_path()):
                    success = f"Account '{username}' created successfully. You can now log in."
                else:
                    error = "That username is already taken. Please choose another."
        return render_template("create_user.html", error=error, success=success)

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if session.get("username") and session.get("role") == "user":
            return redirect(url_for("user"))
        error = None
        if request.method == "POST":
            username = (request.form.get("username") or "").strip()
            password = request.form.get("password") or ""
            account = db.verify_user(username, password, role="user", db_path=_db_path())
            if account is not None:
                session.clear()
                session.permanent = True
                session["user_id"] = account["id"]
                session["username"] = account["username"]
                session["role"] = account["role"]
                return redirect(url_for("user"))
            error = "Wrong username or password."
        return render_template("login.html", error=error)

    @app.route("/admin_login", methods=["GET", "POST"])
    def admin_login():
        if session.get("username") and session.get("role") == "admin":
            return redirect(url_for("admin"))
        error = None
        if request.method == "POST":
            username = (request.form.get("username") or "").strip()
            password = request.form.get("password") or ""
            account = db.verify_user(username, password, role="admin", db_path=_db_path())
            if account is not None:
                session.clear()
                session.permanent = True
                session["user_id"] = account["id"]
                session["username"] = account["username"]
                session["role"] = account["role"]
                return redirect(url_for("admin"))
            error = "Wrong admin username or password."
        return render_template("admin_login.html", error=error)

    @app.route("/user", methods=["GET"])
    @user_required
    def user():
        account = db.get_user_by_username(session["username"], db_path=_db_path())
        return render_template("user.html", username=account["username"], created_at=account["created_at"])

    @app.route("/admin", methods=["GET"])
    @admin_required
    def admin():
        users = db.list_users(role="user", db_path=_db_path())
        return render_template("admin.html", username=session["username"], users=users)

    @app.route("/admin/reset_password", methods=["GET", "POST"])
    @admin_required
    def reset_password():
        error = None
        success = None
        if request.method == "POST":
            username = (request.form.get("username") or "").strip()
            new_password = request.form.get("password") or ""
            if not username or not new_password:
                error = "Username and new password are required."
            elif len(new_password) < MIN_PASSWORD_LENGTH:
                error = f"New password must be at least {MIN_PASSWORD_LENGTH} characters long."
            else:
                target = db.get_user_by_username(username, db_path=_db_path())
                if target is None:
                    error = f"User '{username}' was not found."
                elif target["role"] != "user":
                    error = "Only regular user passwords can be reset from this panel."
                elif db.update_user_password(username, new_password, db_path=_db_path()):
                    success = f"Password for user '{username}' has been reset."
                else:
                    error = "Failed to reset password. Please try again."
        users = db.list_users(role="user", db_path=_db_path())
        return render_template("admin_reset.html", error=error, success=success, users=users)

    @app.route("/logout", methods=["POST"])
    def logout():
        session.clear()
        flash("You have been logged out.", "info")
        return redirect(url_for("index"))

    return app


app = create_app()

if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")
