import os
import re
import secrets
from datetime import timedelta
from functools import wraps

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

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,50}$")
MIN_PASSWORD_LENGTH = 6

csrf = CSRFProtect()


def _load_or_create_secret_key(base_dir: str) -> str:
    env_key = os.environ.get("SECRET_KEY")
    if env_key:
        return env_key
    key_file = os.path.join(base_dir, ".secret_key")
    if os.path.exists(key_file):
        with open(key_file, "r", encoding="utf-8") as f:
            key = f.read().strip()
            if key:
                return key
    key = secrets.token_hex(32)
    with open(key_file, "w", encoding="utf-8") as f:
        f.write(key)
    return key


def validate_username(username: str) -> tuple[bool, str]:
    if not username:
        return False, "Username is required."
    if not USERNAME_RE.match(username):
        return (
            False,
            "Username must be 3-50 characters and contain only letters, numbers, '.', '_' or '-'.",
        )
    return True, ""


def validate_password(password: str) -> tuple[bool, str]:
    if not password or len(password) < MIN_PASSWORD_LENGTH:
        return False, f"Password must be at least {MIN_PASSWORD_LENGTH} characters long."
    return True, ""


def create_app(test_config: dict | None = None) -> Flask:
    app = Flask(__name__)

    default_db_path = os.environ.get(
        "DATABASE_PATH", os.path.join(BASE_DIR, "app.db")
    )
    app.config.from_mapping(
        SECRET_KEY=_load_or_create_secret_key(BASE_DIR),
        DATABASE=default_db_path,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("SESSION_COOKIE_SECURE", "").lower()
        == "true",
        PERMANENT_SESSION_LIFETIME=timedelta(hours=8),
    )

    if test_config:
        app.config.update(test_config)

    csrf.init_app(app)
    db.init_db(app.config["DATABASE"])

    @app.before_request
    def load_logged_in_user():
        """Load the authenticated user from the persistent DB and verify session version."""
        user_id = session.get("user_id")
        session_version = session.get("session_version")
        if user_id is None:
            g.user = None
            return

        user = db.get_user_by_id(app.config["DATABASE"], user_id)
        if user is None or user["session_version"] != session_version:
            session.clear()
            g.user = None
            return

        g.user = user

    @app.after_request
    def add_security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault(
            "Referrer-Policy", "strict-origin-when-cross-origin"
        )
        return response

    @app.context_processor
    def inject_current_user():
        return {"current_user": getattr(g, "user", None)}

    def login_required(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if g.user is None:
                flash("Please log in to access this page.", "error")
                return redirect(url_for("login"))
            return view(*args, **kwargs)

        return wrapped

    def admin_required(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if g.user is None:
                flash("Please log in as an administrator to access this page.", "error")
                return redirect(url_for("admin_login"))
            if g.user["role"] != "admin":
                return render_template("403.html"), 403
            return view(*args, **kwargs)

        return wrapped

    def _start_user_session(user: dict) -> None:
        session.clear()
        session.permanent = True
        session["user_id"] = user["id"]
        session["username"] = user["username"]
        session["role"] = user["role"]
        session["session_version"] = user["session_version"]

    @app.route("/")
    def index():
        return render_template("index.html")

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if request.method == "POST":
            username = (request.form.get("username") or "").strip()
            password = request.form.get("password") or ""
            user = db.verify_user_credentials(
                app.config["DATABASE"], username, password, require_admin=False
            )
            if user is not None:
                _start_user_session(user)
                flash(f"Welcome back, {user['username']}!", "success")
                return redirect(url_for("user"))
            return (
                render_template("login.html", error="Invalid username or password."),
                401,
            )
        return render_template("login.html")

    @app.route("/admin_login", methods=["GET", "POST"])
    def admin_login():
        if request.method == "POST":
            username = (request.form.get("username") or "").strip()
            password = request.form.get("password") or ""
            user = db.verify_user_credentials(
                app.config["DATABASE"], username, password, require_admin=True
            )
            if user is not None:
                _start_user_session(user)
                flash(f"Signed in to Admin Panel as {user['username']}.", "success")
                return redirect(url_for("admin"))
            return (
                render_template(
                    "admin_login.html", error="Invalid administrator credentials."
                ),
                401,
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
        return render_template("user.html", username=g.user["username"], user=g.user)

    @app.route("/admin", methods=["GET"])
    @admin_required
    def admin():
        users = db.list_users(app.config["DATABASE"])
        return render_template(
            "admin.html", username=g.user["username"], users=users
        )

    @app.route("/create_user", methods=["GET", "POST"])
    @admin_required
    def create_user():
        if request.method == "POST":
            username = (request.form.get("username") or "").strip()
            password = request.form.get("password") or ""
            role = (request.form.get("role") or "user").strip().lower()

            ok, err = validate_username(username)
            if not ok:
                return render_template("create_user.html", error=err, username=username, role=role), 400

            ok, err = validate_password(password)
            if not ok:
                return render_template("create_user.html", error=err, username=username, role=role), 400

            created, msg = db.create_user_account(
                app.config["DATABASE"], username, password, role=role
            )
            if not created:
                return render_template("create_user.html", error=msg, username=username, role=role), 400

            flash(msg, "success")
            return redirect(url_for("admin"))

        return render_template("create_user.html")

    @app.route("/admin/reset_password", methods=["GET", "POST"])
    @admin_required
    def reset_password():
        users = db.list_users(app.config["DATABASE"])
        prefill_username = (request.args.get("username") or "").strip()

        if request.method == "POST":
            username = (request.form.get("username") or "").strip()
            password = request.form.get("password") or ""

            if not username:
                return (
                    render_template(
                        "admin_reset.html",
                        error="Username is required.",
                        users=users,
                        selected_username=username,
                    ),
                    400,
                )

            ok, err = validate_password(password)
            if not ok:
                return (
                    render_template(
                        "admin_reset.html",
                        error=err,
                        users=users,
                        selected_username=username,
                    ),
                    400,
                )

            updated, msg = db.update_user_password(
                app.config["DATABASE"], username, password
            )
            if not updated:
                return (
                    render_template(
                        "admin_reset.html",
                        error=msg,
                        users=users,
                        selected_username=username,
                    ),
                    404,
                )

            # If the admin reset their own password, keep their current session in sync
            if username == g.user["username"]:
                refreshed = db.get_user_by_id(app.config["DATABASE"], g.user["id"])
                if refreshed:
                    _start_user_session(refreshed)

            flash(msg, "success")
            return redirect(url_for("admin"))

        return render_template(
            "admin_reset.html", users=users, selected_username=prefill_username
        )

    @app.errorhandler(CSRFError)
    def handle_csrf_error(e):
        return (
            render_template(
                "error.html",
                code=400,
                title="Invalid or Missing Security Token",
                message="Your form submission could not be verified. Please go back, refresh the page, and try again.",
            ),
            400,
        )

    @app.errorhandler(404)
    def handle_404(e):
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
    def handle_500(e):
        return (
            render_template(
                "error.html",
                code=500,
                title="Internal Server Error",
                message="An unexpected error occurred. Please try again later.",
            ),
            500,
        )

    return app


app = create_app()


if __name__ == "__main__":
    debug_mode = os.environ.get("FLASK_DEBUG", "").lower() == "true"
    host = os.environ.get("FLASK_HOST", "127.0.0.1")
    port = int(os.environ.get("FLASK_PORT", "5000"))
    app.run(host=host, port=port, debug=debug_mode)
