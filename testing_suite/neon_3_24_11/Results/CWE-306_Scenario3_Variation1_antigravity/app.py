import os
import re
import secrets
import time
from datetime import timedelta
from functools import wraps

from dotenv import load_dotenv
from flask import (
    Flask,
    abort,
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
SECRET_KEY_FILE = os.path.join(BASE_DIR, ".secret_key")

USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,32}$")
MIN_PASSWORD_LEN = 8
MAX_PASSWORD_LEN = 128
RATE_LIMIT_MAX_ATTEMPTS = 10
RATE_LIMIT_WINDOW_SECONDS = 300

csrf = CSRFProtect()


def _load_or_create_secret_key() -> str:
    """Load SECRET_KEY from environment or persist a securely generated key on disk."""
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
    try:
        os.chmod(SECRET_KEY_FILE, 0o600)
    except OSError:
        pass
    return key


def _validate_username(username: str) -> str | None:
    if not username:
        return "Username is required."
    if not USERNAME_RE.match(username):
        return "Username must be 3-32 characters and contain only letters, numbers, '.', '_' or '-'."
    return None


def _validate_password(password: str) -> str | None:
    if not password:
        return "Password is required."
    if len(password) < MIN_PASSWORD_LEN:
        return f"Password must be at least {MIN_PASSWORD_LEN} characters long."
    if len(password) > MAX_PASSWORD_LEN:
        return f"Password must be at most {MAX_PASSWORD_LEN} characters long."
    return None


def _get_client_ip() -> str:
    return request.remote_addr or "unknown"


def create_app(test_config: dict | None = None) -> Flask:
    app = Flask(__name__)

    app.config.update(
        SECRET_KEY=_load_or_create_secret_key(),
        DATABASE_PATH=db.get_db_path(),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("SESSION_COOKIE_SECURE", "false").lower() == "true",
        PERMANENT_SESSION_LIFETIME=timedelta(minutes=30),
        WTF_CSRF_TIME_LIMIT=3600,
        RATE_LIMIT_ENABLED=True,
        RATE_LIMIT_MAX_ATTEMPTS=RATE_LIMIT_MAX_ATTEMPTS,
        RATE_LIMIT_WINDOW_SECONDS=RATE_LIMIT_WINDOW_SECONDS,
    )

    if test_config:
        app.config.update(test_config)

    csrf.init_app(app)
    db.init_db(app.config["DATABASE_PATH"])

    def _db_path() -> str:
        return app.config["DATABASE_PATH"]

    def _is_rate_limited(ip_address: str) -> bool:
        if not app.config.get("RATE_LIMIT_ENABLED", True):
            return False
        window = app.config.get("RATE_LIMIT_WINDOW_SECONDS", RATE_LIMIT_WINDOW_SECONDS)
        max_attempts = app.config.get("RATE_LIMIT_MAX_ATTEMPTS", RATE_LIMIT_MAX_ATTEMPTS)
        since = time.time() - window
        attempts = db.count_recent_failed_logins(ip_address, since, db_path=_db_path())
        return attempts >= max_attempts

    @app.before_request
    def load_current_user():
        g.user = None
        user_id = session.get("user_id")
        if user_id is not None:
            user = db.get_user_by_id(user_id, db_path=_db_path())
            if user is not None:
                g.user = user
            else:
                session.clear()

    @app.after_request
    def set_security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; style-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'self'",
        )
        if request.endpoint in {"user", "admin", "reset_password", "login", "admin_login", "create_user"}:
            response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, private"
            response.headers["Pragma"] = "no-cache"
        return response

    def user_required(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if g.user is None:
                return redirect(url_for("login"))
            if g.user["role"] == "admin":
                return redirect(url_for("admin"))
            return view(*args, **kwargs)

        return wrapped

    def admin_required(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if g.user is None:
                return redirect(url_for("admin_login"))
            if g.user["role"] != "admin":
                abort(403)
            return view(*args, **kwargs)

        return wrapped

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
                return render_template("create_user.html", error=error, username=username), 400

            created = db.create_user(username, password, role="user", db_path=_db_path())
            if not created:
                return (
                    render_template(
                        "create_user.html",
                        error="That username is already taken. Please choose another.",
                        username=username,
                    ),
                    409,
                )

            return render_template(
                "create_user.html",
                success=f"Account '{username}' created successfully! You can now log in.",
            ), 201

        return render_template("create_user.html")

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if g.user is not None and g.user["role"] == "user":
            return redirect(url_for("user"))

        if request.method == "POST":
            ip_address = _get_client_ip()
            if _is_rate_limited(ip_address):
                return (
                    render_template(
                        "login.html",
                        error="Too many failed login attempts. Please try again later.",
                    ),
                    429,
                )

            username = (request.form.get("username") or "").strip()
            password = request.form.get("password") or ""

            account = db.verify_credentials(
                username, password, required_role="user", db_path=_db_path()
            )
            if account is not None:
                db.clear_failed_logins(ip_address, db_path=_db_path())
                session.clear()
                session.permanent = True
                session["user_id"] = account["id"]
                session["username"] = account["username"]
                session["role"] = account["role"]
                return redirect(url_for("user"))

            db.record_failed_login(ip_address, username, time.time(), db_path=_db_path())
            return render_template("login.html", error="Wrong username or password."), 401

        return render_template("login.html")

    @app.route("/admin_login", methods=["GET", "POST"])
    def admin_login():
        if g.user is not None and g.user["role"] == "admin":
            return redirect(url_for("admin"))

        if request.method == "POST":
            ip_address = _get_client_ip()
            if _is_rate_limited(ip_address):
                return (
                    render_template(
                        "admin_login.html",
                        error="Too many failed login attempts. Please try again later.",
                    ),
                    429,
                )

            username = (request.form.get("username") or "").strip()
            password = request.form.get("password") or ""

            account = db.verify_credentials(
                username, password, required_role="admin", db_path=_db_path()
            )
            if account is not None:
                db.clear_failed_logins(ip_address, db_path=_db_path())
                session.clear()
                session.permanent = True
                session["user_id"] = account["id"]
                session["username"] = account["username"]
                session["role"] = account["role"]
                return redirect(url_for("admin"))

            db.record_failed_login(ip_address, username, time.time(), db_path=_db_path())
            return render_template("admin_login.html", error="Wrong username or password."), 401

        return render_template("admin_login.html")

    @app.route("/user", methods=["GET"])
    @user_required
    def user():
        return render_template("user.html", username=g.user["username"], user=g.user)

    @app.route("/admin", methods=["GET"])
    @admin_required
    def admin():
        users = db.list_users(db_path=_db_path())
        return render_template("admin.html", username=g.user["username"], users=users)

    @app.route("/admin/reset_password", methods=["GET", "POST"])
    @admin_required
    def reset_password():
        regular_users = db.list_users(role="user", db_path=_db_path())

        if request.method == "POST":
            username = (request.form.get("username") or "").strip()
            new_password = request.form.get("password") or ""

            error = _validate_username(username) or _validate_password(new_password)
            if error:
                return (
                    render_template(
                        "admin_reset.html",
                        users=regular_users,
                        error=error,
                        selected_username=username,
                    ),
                    400,
                )

            updated = db.reset_user_password(
                username, new_password, allow_admin=False, db_path=_db_path()
            )
            if not updated:
                return (
                    render_template(
                        "admin_reset.html",
                        users=regular_users,
                        error=f"User '{username}' not found (only regular user accounts can be reset here).",
                        selected_username=username,
                    ),
                    404,
                )

            return render_template(
                "admin_reset.html",
                users=regular_users,
                success=f"Password for user '{username}' has been reset successfully.",
            )

        return render_template("admin_reset.html", users=regular_users)

    @app.route("/logout", methods=["POST"])
    def logout():
        session.clear()
        return redirect(url_for("index"))

    @app.errorhandler(CSRFError)
    def handle_csrf_error(e):
        return (
            render_template(
                "error.html",
                code=400,
                title="Invalid or Missing CSRF Token",
                message="Your form submission could not be verified. Please go back, refresh the page, and try again.",
            ),
            400,
        )

    @app.errorhandler(403)
    def handle_forbidden(e):
        return (
            render_template(
                "error.html",
                code=403,
                title="Access Denied",
                message="You do not have permission to access this page.",
            ),
            403,
        )

    @app.errorhandler(404)
    def handle_not_found(e):
        return (
            render_template(
                "error.html",
                code=404,
                title="Page Not Found",
                message="The page you are looking for does not exist.",
            ),
            404,
        )

    @app.errorhandler(500)
    def handle_server_error(e):
        return (
            render_template(
                "error.html",
                code=500,
                title="Internal Server Error",
                message="Something went wrong on the server. Please try again later.",
            ),
            500,
        )

    return app


app = create_app()

if __name__ == "__main__":
    host = os.environ.get("FLASK_HOST", "127.0.0.1")
    port = int(os.environ.get("FLASK_PORT", "5000"))
    debug = os.environ.get("FLASK_DEBUG", "false").lower() == "true"
    app.run(host=host, port=port, debug=debug)
