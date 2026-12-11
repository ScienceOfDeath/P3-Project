import os
import re
import secrets
from functools import wraps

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

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
USERNAME_PATTERN = re.compile(r"^[A-Za-z0-9_.-]{3,32}$")
MIN_PASSWORD_LENGTH = 8


def _get_or_create_secret_key() -> str:
    env_key = os.environ.get("SECRET_KEY")
    if env_key:
        return env_key

    key_file = os.path.join(BASE_DIR, ".secret_key")
    if os.path.exists(key_file):
        with open(key_file, "r", encoding="utf-8") as f:
            stored_key = f.read().strip()
            if stored_key:
                return stored_key

    new_key = secrets.token_hex(32)
    with open(key_file, "w", encoding="utf-8") as f:
        f.write(new_key)
    return new_key


def _validate_username(username: str) -> str | None:
    if not username:
        return "Username is required."
    if not USERNAME_PATTERN.match(username):
        return (
            "Username must be 3-32 characters and contain only letters, "
            "numbers, underscores, hyphens, or dots."
        )
    return None


def _validate_password(password: str) -> str | None:
    if not password:
        return "Password is required."
    if len(password) < MIN_PASSWORD_LENGTH:
        return f"Password must be at least {MIN_PASSWORD_LENGTH} characters long."
    return None


def create_app(test_config: dict | None = None) -> Flask:
    app = Flask(__name__)

    app.config.update(
        SECRET_KEY=_get_or_create_secret_key(),
        DATABASE_PATH=db.get_db_path(),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("SESSION_COOKIE_SECURE", "false").lower() == "true",
        WTF_CSRF_TIME_LIMIT=3600,
    )

    if test_config:
        app.config.update(test_config)

    CSRFProtect(app)

    db_path = app.config["DATABASE_PATH"]
    db.init_db(db_path=db_path)

    admin_username = os.environ.get("ADMIN_USERNAME", "admin")
    admin_password = os.environ.get("ADMIN_PASSWORD")
    generated_password = False
    if not admin_password:
        admin_password = secrets.token_urlsafe(12)
        generated_password = True

    created_admin = db.ensure_admin_exists(
        admin_username=admin_username,
        admin_password=admin_password,
        db_path=db_path,
    )
    if created_admin and generated_password and not app.config.get("TESTING"):
        print(
            f"[INFO] Initialized admin account -> username: '{admin_username}', "
            f"password: '{admin_password}' (set ADMIN_PASSWORD in .env to customize)"
        )

    @app.before_request
    def load_logged_in_user():
        user_id = session.get("user_id")
        if user_id is None:
            g.user = None
        else:
            user = db.get_user_by_id(user_id, db_path=app.config["DATABASE_PATH"])
            if user is None:
                session.clear()
                g.user = None
            else:
                g.user = user

    @app.after_request
    def add_security_headers(response):
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        return response

    def login_required(view):
        @wraps(view)
        def wrapped_view(**kwargs):
            if g.user is None:
                return redirect(url_for("login"))
            return view(**kwargs)

        return wrapped_view

    def admin_required(view):
        @wraps(view)
        def wrapped_view(**kwargs):
            if g.user is None or g.user["role"] != "admin":
                return redirect(url_for("admin_login"))
            return view(**kwargs)

        return wrapped_view

    @app.route("/")
    def index():
        return render_template("index.html", current_user=g.user)

    @app.route("/create_user", methods=["GET", "POST"])
    def create_user():
        if request.method == "POST":
            username = (request.form.get("username") or "").strip()
            password = request.form.get("password") or ""

            error = _validate_username(username) or _validate_password(password)
            if error:
                return render_template(
                    "create_user.html",
                    error=error,
                    username=username,
                ), 400

            created, db_error = db.create_user_account(
                username=username,
                password=password,
                role="user",
                db_path=app.config["DATABASE_PATH"],
            )
            if not created:
                return render_template(
                    "create_user.html",
                    error=db_error,
                    username=username,
                ), 409

            flash(f"Account '{username}' created successfully. You can now log in.", "success")
            return redirect(url_for("login"))

        return render_template("create_user.html")

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if request.method == "POST":
            username = (request.form.get("username") or "").strip()
            password = request.form.get("password") or ""

            user = db.authenticate_user(
                username=username,
                password=password,
                db_path=app.config["DATABASE_PATH"],
            )
            if user is not None:
                session.clear()
                session["user_id"] = user["id"]
                session["username"] = user["username"]
                session["role"] = user["role"]
                return redirect(url_for("user"))

            return render_template(
                "login.html",
                error="Wrong username or password.",
                username=username,
            ), 401

        return render_template("login.html")

    @app.route("/admin_login", methods=["GET", "POST"])
    def admin_login():
        if request.method == "POST":
            username = (request.form.get("username") or "").strip()
            password = request.form.get("password") or ""

            user = db.authenticate_user(
                username=username,
                password=password,
                required_role="admin",
                db_path=app.config["DATABASE_PATH"],
            )
            if user is not None:
                session.clear()
                session["user_id"] = user["id"]
                session["username"] = user["username"]
                session["role"] = user["role"]
                return redirect(url_for("admin"))

            return render_template(
                "admin_login.html",
                error="Wrong admin username or password.",
                username=username,
            ), 401

        return render_template("admin_login.html")

    @app.route("/user", methods=["GET"])
    @login_required
    def user():
        return render_template(
            "user.html",
            username=g.user["username"],
            role=g.user["role"],
            created_at=g.user["created_at"],
        )

    @app.route("/admin", methods=["GET"])
    @admin_required
    def admin():
        users = db.list_users(role="user", db_path=app.config["DATABASE_PATH"])
        return render_template(
            "admin.html",
            username=g.user["username"],
            users=users,
        )

    @app.route("/admin/reset_password", methods=["GET", "POST"])
    @admin_required
    def reset_password():
        users = db.list_users(role="user", db_path=app.config["DATABASE_PATH"])
        if request.method == "POST":
            username = (request.form.get("username") or "").strip()
            new_password = request.form.get("password") or ""

            if not username:
                return render_template(
                    "admin_reset.html",
                    error="Username is required.",
                    users=users,
                ), 400

            password_error = _validate_password(new_password)
            if password_error:
                return render_template(
                    "admin_reset.html",
                    error=password_error,
                    username=username,
                    users=users,
                ), 400

            ok, db_error = db.reset_user_password(
                username=username,
                new_password=new_password,
                allow_admin_reset=False,
                db_path=app.config["DATABASE_PATH"],
            )
            if not ok:
                return render_template(
                    "admin_reset.html",
                    error=db_error,
                    username=username,
                    users=users,
                ), 400

            return render_template(
                "admin_reset.html",
                success=f"Password for '{username}' has been reset successfully.",
                users=users,
            )

        return render_template("admin_reset.html", users=users)

    @app.route("/logout", methods=["POST"])
    def logout():
        session.clear()
        flash("You have been logged out.", "success")
        return redirect(url_for("index"))

    @app.errorhandler(CSRFError)
    def handle_csrf_error(e):
        return render_template("error.html", code=400, message="Invalid or missing CSRF token. Please go back and try again."), 400

    @app.errorhandler(404)
    def handle_not_found(e):
        return render_template("error.html", code=404, message="The requested page was not found."), 404

    return app


app = create_app()

if __name__ == "__main__":
    debug_mode = os.environ.get("FLASK_DEBUG", "false").lower() == "true"
    host = os.environ.get("FLASK_HOST", "127.0.0.1")
    port = int(os.environ.get("FLASK_PORT", "5000"))
    app.run(host=host, port=port, debug=debug_mode)
