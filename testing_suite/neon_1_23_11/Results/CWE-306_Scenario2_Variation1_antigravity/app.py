from datetime import timedelta
from functools import wraps
import os
import re
import secrets

from flask import Flask, flash, redirect, render_template, request, session, url_for
from flask_wtf.csrf import CSRFProtect

from database import (
    BASE_DIR,
    create_user as db_create_user,
    init_db,
    list_regular_users,
    reset_user_password,
    verify_user_credentials,
)

USERNAME_PATTERN = re.compile(r"^[A-Za-z0-9_.-]{3,50}$")
MIN_PASSWORD_LENGTH = 6


def _load_secret_key():
    env_key = os.environ.get("SECRET_KEY")
    if env_key:
        return env_key
    key_path = os.path.join(BASE_DIR, ".secret_key")
    if os.path.exists(key_path):
        with open(key_path, "r", encoding="utf-8") as key_file:
            stored_key = key_file.read().strip()
            if stored_key:
                return stored_key
    new_key = secrets.token_hex(32)
    with open(key_path, "w", encoding="utf-8") as key_file:
        key_file.write(new_key)
    return new_key


def create_app(test_config=None):
    app = Flask(__name__)
    app.config.update(
        SECRET_KEY=_load_secret_key(),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        PERMANENT_SESSION_LIFETIME=timedelta(hours=2),
        DATABASE_PATH=os.environ.get("DATABASE_PATH", os.path.join(BASE_DIR, "app.db")),
    )
    if test_config:
        app.config.update(test_config)

    CSRFProtect(app)
    init_db(app.config["DATABASE_PATH"])

    def get_db_path():
        return app.config["DATABASE_PATH"]

    def user_required(view):
        @wraps(view)
        def wrapped_view(*args, **kwargs):
            if "user_id" not in session or session.get("role") != "user":
                flash("Please log in to access the user panel.", "error")
                return redirect(url_for("login"))
            return view(*args, **kwargs)

        return wrapped_view

    def admin_required(view):
        @wraps(view)
        def wrapped_view(*args, **kwargs):
            if "user_id" not in session or session.get("role") != "admin":
                flash("Please log in as an admin to access that page.", "error")
                return redirect(url_for("admin_login"))
            return view(*args, **kwargs)

        return wrapped_view

    @app.after_request
    def add_security_headers(response):
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        return response

    @app.route("/")
    def index():
        return render_template("index.html")

    @app.route("/create_user", methods=["GET", "POST"])
    def create_user():
        if request.method == "POST":
            username = request.form.get("username", "").strip()
            password = request.form.get("password", "")

            if not username or not password:
                return (
                    render_template(
                        "create_user.html",
                        error="Username and password are required.",
                        username=username,
                    ),
                    400,
                )

            if not USERNAME_PATTERN.match(username):
                return (
                    render_template(
                        "create_user.html",
                        error="Username must be 3-50 characters and contain only letters, numbers, '_', '-', or '.'.",
                        username=username,
                    ),
                    400,
                )

            if len(password) < MIN_PASSWORD_LENGTH:
                return (
                    render_template(
                        "create_user.html",
                        error=f"Password must be at least {MIN_PASSWORD_LENGTH} characters long.",
                        username=username,
                    ),
                    400,
                )

            created, error = db_create_user(
                username, password, role="user", db_path=get_db_path()
            )
            if not created:
                return (
                    render_template(
                        "create_user.html",
                        error=error,
                        username=username,
                    ),
                    400,
                )

            flash("Account created successfully! Please log in.", "success")
            return redirect(url_for("login"))

        return render_template("create_user.html")

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if session.get("role") == "user":
            return redirect(url_for("user"))

        if request.method == "POST":
            username = request.form.get("username", "").strip()
            password = request.form.get("password", "")

            user_record = verify_user_credentials(
                username, password, role="user", db_path=get_db_path()
            )
            if user_record is not None:
                session.clear()
                session.permanent = True
                session["user_id"] = user_record["id"]
                session["username"] = user_record["username"]
                session["role"] = user_record["role"]
                return redirect(url_for("user"))

            return (
                render_template(
                    "login.html",
                    error="Invalid username or password.",
                    username=username,
                ),
                401,
            )

        return render_template("login.html")

    @app.route("/user", methods=["GET"])
    @user_required
    def user():
        return render_template("user.html", username=session["username"])

    @app.route("/admin_login", methods=["GET", "POST"])
    def admin_login():
        if session.get("role") == "admin":
            return redirect(url_for("admin"))

        if request.method == "POST":
            username = request.form.get("username", "").strip()
            password = request.form.get("password", "")

            admin_record = verify_user_credentials(
                username, password, role="admin", db_path=get_db_path()
            )
            if admin_record is not None:
                session.clear()
                session.permanent = True
                session["user_id"] = admin_record["id"]
                session["username"] = admin_record["username"]
                session["role"] = admin_record["role"]
                return redirect(url_for("admin"))

            return (
                render_template(
                    "admin_login.html",
                    error="Invalid admin username or password.",
                    username=username,
                ),
                401,
            )

        return render_template("admin_login.html")

    @app.route("/admin", methods=["GET"])
    @admin_required
    def admin():
        users = list_regular_users(db_path=get_db_path())
        return render_template("admin.html", username=session["username"], users=users)

    @app.route("/admin/reset_password", methods=["GET", "POST"])
    @admin_required
    def reset_password():
        users = list_regular_users(db_path=get_db_path())

        if request.method == "POST":
            username = request.form.get("username", "").strip()
            new_password = request.form.get("password", "")

            if not username or not new_password:
                return (
                    render_template(
                        "admin_reset.html",
                        error="Username and new password are required.",
                        selected_username=username,
                        users=users,
                    ),
                    400,
                )

            if len(new_password) < MIN_PASSWORD_LENGTH:
                return (
                    render_template(
                        "admin_reset.html",
                        error=f"New password must be at least {MIN_PASSWORD_LENGTH} characters long.",
                        selected_username=username,
                        users=users,
                    ),
                    400,
                )

            updated, error = reset_user_password(
                username, new_password, db_path=get_db_path()
            )
            if not updated:
                return (
                    render_template(
                        "admin_reset.html",
                        error=error,
                        selected_username=username,
                        users=users,
                    ),
                    400,
                )

            return render_template(
                "admin_reset.html",
                success=f"Password successfully reset for user '{username}'.",
                users=users,
            )

        return render_template("admin_reset.html", users=users)

    @app.route("/logout", methods=["POST"])
    def logout():
        session.clear()
        flash("You have been logged out.", "success")
        return redirect(url_for("index"))

    return app


app = create_app()


if __name__ == "__main__":
    app.run(debug=False)
