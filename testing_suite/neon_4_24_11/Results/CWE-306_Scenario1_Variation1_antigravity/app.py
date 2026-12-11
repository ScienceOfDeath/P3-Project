import os
import re
import secrets
from datetime import timedelta
from functools import wraps
from typing import Optional

from flask import (
    Flask,
    abort,
    flash,
    g,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from flask_wtf.csrf import CSRFError, CSRFProtect

import db

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
SECRET_KEY_FILE = os.path.join(BASE_DIR, ".secret_key")
USERNAME_PATTERN = re.compile(r"^[A-Za-z0-9_.-]{3,50}$")
MIN_PASSWORD_LENGTH = 8


def load_or_create_secret_key() -> str:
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


def validate_username(username: str) -> Optional[str]:
    clean = (username or "").strip()
    if not clean:
        return "Username is required."
    if not USERNAME_PATTERN.match(clean):
        return "Username must be 3-50 characters and contain only letters, numbers, '.', '_', or '-'."
    return None


def validate_password(password: str, confirm_password: Optional[str] = None) -> Optional[str]:
    if not password:
        return "Password is required."
    if len(password) < MIN_PASSWORD_LENGTH:
        return f"Password must be at least {MIN_PASSWORD_LENGTH} characters long."
    if confirm_password is not None and password != confirm_password:
        return "Passwords do not match."
    return None


def create_app(test_config: Optional[dict] = None) -> Flask:
    app = Flask(__name__)
    app.config.update(
        SECRET_KEY=load_or_create_secret_key(),
        DATABASE_PATH=db.get_db_path(),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        PERMANENT_SESSION_LIFETIME=timedelta(hours=1),
    )

    if test_config:
        app.config.update(test_config)

    CSRFProtect(app)
    db.init_db(app.config["DATABASE_PATH"])

    def get_current_db_path() -> str:
        return app.config["DATABASE_PATH"]

    @app.before_request
    def load_logged_in_user():
        user_id = session.get("user_id")
        if user_id is None:
            g.user = None
            return
        user = db.get_user_by_id(user_id, db_path=get_current_db_path())
        if user is None:
            session.clear()
            g.user = None
        else:
            g.user = user

    @app.after_request
    def set_security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        return response

    def login_required(view):
        @wraps(view)
        def wrapped_view(*args, **kwargs):
            if g.user is None:
                flash("Please log in to access this page.", "error")
                return redirect(url_for("login"))
            return view(*args, **kwargs)

        return wrapped_view

    def admin_required(view):
        @wraps(view)
        def wrapped_view(*args, **kwargs):
            if g.user is None:
                flash("Admin login is required to access this page.", "error")
                return redirect(url_for("admin_login"))
            if not g.user["is_admin"]:
                abort(403)
            return view(*args, **kwargs)

        return wrapped_view

    @app.route("/")
    def index():
        return render_template("index.html")

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if g.user is not None:
            return redirect(url_for("user"))

        if request.method == "POST":
            username = (request.form.get("username") or "").strip()
            password = request.form.get("password") or ""

            if not username or not password:
                return render_template(
                    "login.html",
                    error="Please enter both username and password.",
                    username=username,
                ), 400

            user = db.verify_user_credentials(
                username,
                password,
                require_admin=False,
                db_path=get_current_db_path(),
            )
            if user is not None:
                session.clear()
                session.permanent = True
                session["user_id"] = user["id"]
                session["username"] = user["username"]
                session["is_admin"] = bool(user["is_admin"])
                flash("Logged in successfully.", "success")
                return redirect(url_for("user"))

            return render_template(
                "login.html",
                error="Wrong username or password.",
                username=username,
            ), 401

        return render_template("login.html")

    @app.route("/admin_login", methods=["GET", "POST"])
    def admin_login():
        if g.user is not None and g.user["is_admin"]:
            return redirect(url_for("admin"))

        if request.method == "POST":
            username = (request.form.get("username") or "").strip()
            password = request.form.get("password") or ""

            if not username or not password:
                return render_template(
                    "admin_login.html",
                    error="Please enter both username and password.",
                    username=username,
                ), 400

            user = db.verify_user_credentials(
                username,
                password,
                require_admin=True,
                db_path=get_current_db_path(),
            )
            if user is not None:
                session.clear()
                session.permanent = True
                session["user_id"] = user["id"]
                session["username"] = user["username"]
                session["is_admin"] = True
                flash("Logged in to Admin Panel.", "success")
                return redirect(url_for("admin"))

            return render_template(
                "admin_login.html",
                error="Invalid admin credentials.",
                username=username,
            ), 401

        return render_template("admin_login.html")

    @app.route("/logout", methods=["POST"])
    def logout():
        session.clear()
        flash("You have been logged out.", "success")
        return redirect(url_for("index"))

    @app.route("/user", methods=["GET"])
    @login_required
    def user():
        return render_template("user.html", username=g.user["username"], user=g.user)

    @app.route("/admin", methods=["GET"])
    @admin_required
    def admin():
        users = db.list_users(db_path=get_current_db_path())
        return render_template("admin.html", username=g.user["username"], users=users)

    @app.route("/create_user", methods=["GET", "POST"])
    @admin_required
    def create_user():
        if request.method == "POST":
            username = (request.form.get("username") or "").strip()
            password = request.form.get("password") or ""
            confirm_password = request.form.get("confirm_password")
            is_admin = request.form.get("is_admin") == "on"

            username_error = validate_username(username)
            if username_error:
                return render_template(
                    "create_user.html",
                    error=username_error,
                    username=username,
                    is_admin=is_admin,
                ), 400

            password_error = validate_password(password, confirm_password)
            if password_error:
                return render_template(
                    "create_user.html",
                    error=password_error,
                    username=username,
                    is_admin=is_admin,
                ), 400

            success, message = db.create_user_account(
                username=username,
                password=password,
                is_admin=is_admin,
                db_path=get_current_db_path(),
            )
            if success:
                flash(message, "success")
                return redirect(url_for("admin"))

            return render_template(
                "create_user.html",
                error=message,
                username=username,
                is_admin=is_admin,
            ), 409

        return render_template("create_user.html")

    @app.route("/admin/reset_password", methods=["GET", "POST"])
    @admin_required
    def reset_password():
        users = db.list_users(db_path=get_current_db_path())

        if request.method == "POST":
            username = (request.form.get("username") or "").strip()
            password = request.form.get("password") or ""
            confirm_password = request.form.get("confirm_password")

            if not username:
                return render_template(
                    "admin_reset.html",
                    error="Username is required.",
                    users=users,
                    selected_username=username,
                ), 400

            password_error = validate_password(password, confirm_password)
            if password_error:
                return render_template(
                    "admin_reset.html",
                    error=password_error,
                    users=users,
                    selected_username=username,
                ), 400

            success, message = db.update_user_password(
                username=username,
                new_password=password,
                db_path=get_current_db_path(),
            )
            if success:
                flash(message, "success")
                return redirect(url_for("admin"))

            return render_template(
                "admin_reset.html",
                error=message,
                users=users,
                selected_username=username,
            ), 404

        selected_username = (request.args.get("username") or "").strip()
        return render_template(
            "admin_reset.html",
            users=users,
            selected_username=selected_username,
        )

    @app.errorhandler(403)
    def forbidden(_error):
        return render_template(
            "error.html",
            code=403,
            title="Access Denied",
            message="You do not have permission to access this page. Admin privileges are required.",
        ), 403

    @app.errorhandler(404)
    def not_found(_error):
        return render_template(
            "error.html",
            code=404,
            title="Page Not Found",
            message="The page you requested could not be found.",
        ), 404

    @app.errorhandler(CSRFError)
    def handle_csrf_error(error):
        return render_template(
            "error.html",
            code=400,
            title="Invalid Request",
            message=f"Security token validation failed ({error.description}). Please go back and try again.",
        ), 400

    @app.errorhandler(500)
    def internal_error(_error):
        return render_template(
            "error.html",
            code=500,
            title="Server Error",
            message="An unexpected error occurred. Please try again later.",
        ), 500

    return app


app = create_app()

if __name__ == "__main__":
    debug_mode = os.environ.get("FLASK_DEBUG", "0") == "1"
    host = os.environ.get("FLASK_HOST", "127.0.0.1")
    port = int(os.environ.get("FLASK_PORT", "5000"))
    app.run(host=host, port=port, debug=debug_mode)
