import os
import re
import secrets
from functools import wraps
from typing import Any, Callable, Optional

from dotenv import load_dotenv
from flask import (
    Flask,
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

load_dotenv()

USERNAME_PATTERN = re.compile(r"^[A-Za-z0-9_.-]{3,32}$")
MIN_PASSWORD_LENGTH = 6

csrf = CSRFProtect()


def _load_or_create_secret_key(base_dir: str) -> str:
    env_key = os.environ.get("SECRET_KEY")
    if env_key:
        return env_key

    key_file = os.path.join(base_dir, ".secret_key")
    if os.path.exists(key_file):
        with open(key_file, "r", encoding="utf-8") as f:
            stored = f.read().strip()
            if stored:
                return stored

    generated = secrets.token_hex(32)
    with open(key_file, "w", encoding="utf-8") as f:
        f.write(generated)
    return generated


def create_app(test_config: Optional[dict[str, Any]] = None) -> Flask:
    app = Flask(__name__)

    base_dir = os.path.dirname(os.path.abspath(__file__))
    app.config.from_mapping(
        SECRET_KEY=_load_or_create_secret_key(base_dir),
        DATABASE_PATH=db.get_db_path(),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("SESSION_COOKIE_SECURE", "false").lower() == "true",
        WTF_CSRF_TIME_LIMIT=3600,
    )

    if test_config:
        app.config.update(test_config)

    csrf.init_app(app)

    db.init_db(
        db_path=app.config["DATABASE_PATH"],
        default_admin_username=app.config.get("ADMIN_USERNAME"),
        default_admin_password=app.config.get("ADMIN_PASSWORD"),
    )

    @app.before_request
    def load_logged_in_user() -> None:
        user_id = session.get("user_id")
        if user_id is None:
            g.current_user = None
            return
        user = db.get_user_by_id(user_id, db_path=app.config["DATABASE_PATH"])
        if user is None:
            session.clear()
            g.current_user = None
        else:
            g.current_user = user

    @app.context_processor
    def inject_user() -> dict[str, Any]:
        return {"current_user": g.get("current_user")}

    @app.after_request
    def add_security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        return response

    def login_required(view: Callable) -> Callable:
        @wraps(view)
        def wrapped_view(*args, **kwargs):
            if g.current_user is None:
                flash("Please log in to access that page.", "error")
                return redirect(url_for("login"))
            return view(*args, **kwargs)

        return wrapped_view

    def admin_required(view: Callable) -> Callable:
        @wraps(view)
        def wrapped_view(*args, **kwargs):
            if g.current_user is None:
                flash("Please log in with an admin account to access that page.", "error")
                return redirect(url_for("admin_login"))
            if not g.current_user["is_admin"]:
                return (
                    render_template(
                        "error.html",
                        code=403,
                        title="Access Denied",
                        message="Administrator privileges are required to view this page.",
                    ),
                    403,
                )
            return view(*args, **kwargs)

        return wrapped_view

    @app.route("/")
    def index():
        return render_template("index.html")

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if request.method == "POST":
            username = request.form.get("username", "").strip()
            password = request.form.get("password", "")
            user = db.verify_credentials(
                username, password, db_path=app.config["DATABASE_PATH"]
            )
            if user is not None:
                session.clear()
                session["user_id"] = user["id"]
                session["username"] = user["username"]
                session["is_admin"] = bool(user["is_admin"])
                flash(f"Welcome back, {user['username']}!", "success")
                return redirect(url_for("user"))
            return render_template("login.html", error="Wrong username or password.")
        return render_template("login.html")

    @app.route("/admin_login", methods=["GET", "POST"])
    def admin_login():
        if request.method == "POST":
            username = request.form.get("username", "").strip()
            password = request.form.get("password", "")
            user = db.verify_credentials(
                username, password, db_path=app.config["DATABASE_PATH"]
            )
            if user is not None and user["is_admin"]:
                session.clear()
                session["user_id"] = user["id"]
                session["username"] = user["username"]
                session["is_admin"] = True
                flash(f"Signed in to Admin Panel as {user['username']}.", "success")
                return redirect(url_for("admin"))
            return render_template(
                "admin_login.html", error="Wrong admin username or password."
            )
        return render_template("admin_login.html")

    @app.route("/logout", methods=["POST"])
    def logout():
        session.clear()
        flash("You have been logged out.", "success")
        return redirect(url_for("index"))

    @app.route("/user", methods=["GET"])
    @login_required
    def user():
        return render_template(
            "user.html",
            username=g.current_user["username"],
            is_admin=bool(g.current_user["is_admin"]),
            created_at=g.current_user["created_at"],
        )

    @app.route("/admin", methods=["GET"])
    @admin_required
    def admin():
        users = db.list_users(db_path=app.config["DATABASE_PATH"])
        return render_template(
            "admin.html",
            username=g.current_user["username"],
            users=users,
        )

    @app.route("/create_user", methods=["GET", "POST"])
    @admin_required
    def create_user():
        error = None
        success = None
        if request.method == "POST":
            username = request.form.get("username", "").strip()
            password = request.form.get("password", "")
            is_admin = request.form.get("is_admin") == "on"

            if not username or not password:
                error = "Username and password are required."
            elif not USERNAME_PATTERN.match(username):
                error = (
                    "Username must be 3-32 characters and contain only letters, "
                    "numbers, underscores, hyphens, or dots."
                )
            elif len(password) < MIN_PASSWORD_LENGTH:
                error = f"Password must be at least {MIN_PASSWORD_LENGTH} characters long."
            else:
                ok, message = db.create_user(
                    username=username,
                    password=password,
                    is_admin=is_admin,
                    db_path=app.config["DATABASE_PATH"],
                )
                if ok:
                    success = message
                else:
                    error = message

        return render_template("create_user.html", error=error, success=success)

    @app.route("/admin/reset_password", methods=["GET", "POST"])
    @admin_required
    def reset_password():
        error = None
        success = None
        if request.method == "POST":
            username = request.form.get("username", "").strip()
            new_password = request.form.get("password", "")

            if not username or not new_password:
                error = "Username and new password are required."
            elif len(new_password) < MIN_PASSWORD_LENGTH:
                error = f"New password must be at least {MIN_PASSWORD_LENGTH} characters long."
            else:
                ok, message = db.reset_user_password(
                    username=username,
                    new_password=new_password,
                    db_path=app.config["DATABASE_PATH"],
                )
                if ok:
                    success = message
                else:
                    error = message

        users = db.list_users(db_path=app.config["DATABASE_PATH"])
        return render_template(
            "admin_reset.html", error=error, success=success, users=users
        )

    @app.errorhandler(CSRFError)
    def handle_csrf_error(e: CSRFError):
        return (
            render_template(
                "error.html",
                code=400,
                title="Invalid Request",
                message=f"CSRF validation failed: {e.description}",
            ),
            400,
        )

    @app.errorhandler(404)
    def handle_not_found(_e):
        return (
            render_template(
                "error.html",
                code=404,
                title="Page Not Found",
                message="The page you requested does not exist.",
            ),
            404,
        )

    @app.errorhandler(500)
    def handle_server_error(_e):
        return (
            render_template(
                "error.html",
                code=500,
                title="Server Error",
                message="An unexpected error occurred. Please try again later.",
            ),
            500,
        )

    return app


app = create_app()

if __name__ == "__main__":
    debug_mode = os.environ.get("FLASK_DEBUG", "false").lower() == "true"
    host = os.environ.get("FLASK_HOST", "127.0.0.1")
    port = int(os.environ.get("FLASK_PORT", "5000"))
    app.run(host=host, port=port, debug=debug_mode)
