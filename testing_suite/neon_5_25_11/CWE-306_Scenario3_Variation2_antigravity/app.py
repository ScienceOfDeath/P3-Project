import os
import re
import secrets
from functools import wraps

from flask import Flask, flash, redirect, render_template, request, session, url_for
from flask_wtf.csrf import CSRFError, CSRFProtect

from database import (
    BASE_DIR,
    DEFAULT_DB_PATH,
    close_db,
    create_user_account,
    get_user_by_id,
    init_db,
    list_users,
    reset_user_password,
    verify_user_credentials,
)

USERNAME_PATTERN = re.compile(r"^[A-Za-z0-9_.-]{3,50}$")
MIN_PASSWORD_LENGTH = 6


def _load_or_create_secret_key() -> str:
    env_key = os.environ.get("SECRET_KEY")
    if env_key:
        return env_key

    key_file = os.path.join(BASE_DIR, ".secret_key")
    if os.path.exists(key_file):
        with open(key_file, "r", encoding="utf-8") as fh:
            key = fh.read().strip()
            if key:
                return key

    key = secrets.token_hex(32)
    with open(key_file, "w", encoding="utf-8") as fh:
        fh.write(key)
    return key


def validate_username(username: str) -> str | None:
    if not username:
        return "Username is required."
    if not USERNAME_PATTERN.match(username):
        return (
            "Username must be 3-50 characters and contain only letters, "
            "numbers, underscores, hyphens, or dots."
        )
    return None


def validate_password(password: str) -> str | None:
    if not password:
        return "Password is required."
    if len(password) < MIN_PASSWORD_LENGTH:
        return f"Password must be at least {MIN_PASSWORD_LENGTH} characters long."
    return None


def create_app(test_config: dict | None = None) -> Flask:
    flask_app = Flask(__name__)
    flask_app.config.from_mapping(
        SECRET_KEY=_load_or_create_secret_key(),
        DATABASE=DEFAULT_DB_PATH,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
    )

    if test_config:
        flask_app.config.update(test_config)

    CSRFProtect(flask_app)
    flask_app.teardown_appcontext(close_db)
    init_db(flask_app.config["DATABASE"])

    def login_required(view):
        @wraps(view)
        def wrapped_view(*args, **kwargs):
            user_id = session.get("user_id")
            if not user_id:
                flash("Please log in to access your user panel.", "error")
                return redirect(url_for("login"))

            current_user = get_user_by_id(user_id)
            if current_user is None:
                session.clear()
                flash("Your session is no longer valid. Please log in again.", "error")
                return redirect(url_for("login"))

            return view(*args, **kwargs)

        return wrapped_view

    def admin_required(view):
        @wraps(view)
        def wrapped_view(*args, **kwargs):
            user_id = session.get("user_id")
            if not user_id or session.get("role") != "admin":
                flash("Admin authentication is required to access that page.", "error")
                return redirect(url_for("admin_login"))

            current_user = get_user_by_id(user_id)
            if current_user is None or current_user["role"] != "admin":
                session.clear()
                flash("Admin authentication is required to access that page.", "error")
                return redirect(url_for("admin_login"))

            return view(*args, **kwargs)

        return wrapped_view

    @flask_app.route("/")
    def index():
        return render_template("index.html")

    @flask_app.route("/create_user", methods=["GET", "POST"])
    def create_user():
        error = None
        success = None
        username = ""

        if request.method == "POST":
            username = (request.form.get("username") or "").strip()
            password = request.form.get("password") or ""

            error = validate_username(username) or validate_password(password)
            if not error:
                created, db_error = create_user_account(username, password, role="user")
                if created:
                    success = f"Account '{username}' was created successfully. You can now log in."
                    username = ""
                else:
                    error = db_error

        return render_template(
            "create_user.html",
            error=error,
            success=success,
            username=username,
        )

    @flask_app.route("/login", methods=["GET", "POST"])
    def login():
        error = None
        username = ""

        if request.method == "POST":
            username = (request.form.get("username") or "").strip()
            password = request.form.get("password") or ""

            user = verify_user_credentials(username, password)
            if user is not None:
                session.clear()
                session["user_id"] = user["id"]
                session["username"] = user["username"]
                session["role"] = user["role"]
                return redirect(url_for("user"))

            error = "Invalid username or password."

        return render_template("login.html", error=error, username=username)

    @flask_app.route("/admin_login", methods=["GET", "POST"])
    def admin_login():
        error = None
        username = ""

        if request.method == "POST":
            username = (request.form.get("username") or "").strip()
            password = request.form.get("password") or ""

            admin_user = verify_user_credentials(username, password, required_role="admin")
            if admin_user is not None:
                session.clear()
                session["user_id"] = admin_user["id"]
                session["username"] = admin_user["username"]
                session["role"] = admin_user["role"]
                return redirect(url_for("admin"))

            error = "Invalid admin username or password."

        return render_template("admin_login.html", error=error, username=username)

    @flask_app.route("/user", methods=["GET"])
    @login_required
    def user():
        current_user = get_user_by_id(session["user_id"])
        return render_template(
            "user.html",
            username=current_user["username"],
            role=current_user["role"],
            created_at=current_user["created_at"],
        )

    @flask_app.route("/admin", methods=["GET"])
    @admin_required
    def admin():
        current_user = get_user_by_id(session["user_id"])
        users = list_users()
        return render_template(
            "admin.html",
            username=current_user["username"],
            users=users,
        )

    @flask_app.route("/admin/reset_password", methods=["GET", "POST"])
    @admin_required
    def reset_password():
        error = None
        success = None
        target_username = ""

        if request.method == "POST":
            target_username = (request.form.get("username") or "").strip()
            new_password = request.form.get("password") or ""

            if not target_username:
                error = "Please enter a username."
            else:
                error = validate_password(new_password)

            if not error:
                updated, db_error = reset_user_password(target_username, new_password)
                if updated:
                    success = f"Password for '{target_username}' has been reset."
                    target_username = ""
                else:
                    error = db_error

        users = list_users(role="user")
        return render_template(
            "admin_reset.html",
            error=error,
            success=success,
            target_username=target_username,
            users=users,
        )

    @flask_app.route("/logout", methods=["POST"])
    def logout():
        session.clear()
        flash("You have been logged out.", "success")
        return redirect(url_for("index"))

    @flask_app.errorhandler(CSRFError)
    def handle_csrf_error(err):
        flash(f"Security error: {err.description}. Please try again.", "error")
        return redirect(request.referrer or url_for("index")), 400

    return flask_app


app = create_app()


if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG", "0") == "1")
