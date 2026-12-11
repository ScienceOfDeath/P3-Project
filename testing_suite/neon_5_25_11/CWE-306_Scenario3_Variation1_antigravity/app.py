import os
import re
import secrets
import sqlite3
import time
from collections import defaultdict
from datetime import timedelta
from functools import wraps

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError, VerificationError, InvalidHashError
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

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
DEFAULT_DB_PATH = os.path.join(BASE_DIR, "database.db")
SECRET_KEY_FILE = os.path.join(BASE_DIR, ".secret_key")

USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,32}$")
MIN_PASSWORD_LENGTH = 8

ph = PasswordHasher()
csrf = CSRFProtect()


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
    try:
        os.chmod(SECRET_KEY_FILE, 0o600)
    except OSError:
        pass
    return key


class SimpleRateLimiter:
    """In-memory sliding-window rate limiter keyed by (endpoint, client_ip)."""

    def __init__(self) -> None:
        self._hits: dict[tuple[str, str], list[float]] = defaultdict(list)

    def is_limited(self, key: tuple[str, str], limit: int, window_seconds: int) -> bool:
        now = time.monotonic()
        cutoff = now - window_seconds
        timestamps = [t for t in self._hits[key] if t > cutoff]
        if len(timestamps) >= limit:
            self._hits[key] = timestamps
            return True
        timestamps.append(now)
        self._hits[key] = timestamps
        return False

    def reset(self) -> None:
        self._hits.clear()


rate_limiter = SimpleRateLimiter()


def create_app(test_config: dict | None = None) -> Flask:
    app = Flask(__name__)

    app.config.from_mapping(
        SECRET_KEY=_load_or_create_secret_key(),
        DATABASE=os.environ.get("DATABASE_PATH", DEFAULT_DB_PATH),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("SESSION_COOKIE_SECURE", "false").lower() == "true",
        PERMANENT_SESSION_LIFETIME=timedelta(hours=1),
        RATELIMIT_ENABLED=True,
        WTF_CSRF_TIME_LIMIT=3600,
    )

    if test_config:
        app.config.update(test_config)

    csrf.init_app(app)

    def get_db() -> sqlite3.Connection:
        if "db" not in g:
            conn = sqlite3.connect(app.config["DATABASE"])
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys = ON")
            g.db = conn
        return g.db

    @app.teardown_appcontext
    def close_db(exception: BaseException | None = None) -> None:
        db = g.pop("db", None)
        if db is not None:
            db.close()

    def init_db() -> None:
        db = get_db()
        db.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL DEFAULT 'user' CHECK(role IN ('user', 'admin')),
                created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        db.commit()

        # Ensure at least one admin account exists
        existing_admin = db.execute(
            "SELECT id FROM users WHERE role = 'admin' LIMIT 1"
        ).fetchone()
        if existing_admin is None:
            admin_username = os.environ.get("ADMIN_USERNAME", "admin").strip() or "admin"
            admin_password = os.environ.get("ADMIN_PASSWORD")
            generated = False
            if not admin_password:
                admin_password = secrets.token_urlsafe(16)
                generated = True
            password_hash = ph.hash(admin_password)
            db.execute(
                "INSERT INTO users (username, password_hash, role) VALUES (?, ?, 'admin')",
                (admin_username, password_hash),
            )
            db.commit()
            if generated and not app.config.get("TESTING"):
                print(
                    f"[INIT] Created default admin account -> username: {admin_username!r}, "
                    f"password: {admin_password!r} (set ADMIN_PASSWORD env var to customize)"
                )

    app.init_db = init_db  # type: ignore[attr-defined]
    app.get_db = get_db  # type: ignore[attr-defined]

    def verify_password(password_hash: str, password: str) -> bool:
        try:
            return ph.verify(password_hash, password)
        except (VerifyMismatchError, VerificationError, InvalidHashError):
            return False

    def check_rate_limit(endpoint: str, limit: int = 10, window_seconds: int = 60) -> bool:
        if not app.config.get("RATELIMIT_ENABLED", True):
            return False
        client_ip = request.remote_addr or "unknown"
        return rate_limiter.is_limited((endpoint, client_ip), limit, window_seconds)

    def get_current_user() -> sqlite3.Row | None:
        user_id = session.get("user_id")
        if not user_id:
            return None
        db = get_db()
        user = db.execute(
            "SELECT id, username, role, created_at FROM users WHERE id = ?",
            (user_id,),
        ).fetchone()
        if user is None:
            session.clear()
        return user

    def login_required(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            user = get_current_user()
            if user is None:
                return redirect(url_for("login"))
            g.user = user
            return view(*args, **kwargs)

        return wrapped

    def admin_required(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            user = get_current_user()
            if user is None:
                return redirect(url_for("admin_login"))
            if user["role"] != "admin":
                abort(403)
            g.user = user
            return view(*args, **kwargs)

        return wrapped

    @app.after_request
    def add_security_headers(response):
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; "
            "style-src 'self'; "
            "script-src 'self'; "
            "object-src 'none'; "
            "base-uri 'self'; "
            "form-action 'self'; "
            "frame-ancestors 'none'"
        )
        return response

    @app.route("/")
    def index():
        current_user = get_current_user()
        return render_template("index.html", current_user=current_user)

    @app.route("/create_user", methods=["GET", "POST"])
    def create_user():
        if request.method == "POST":
            if check_rate_limit("create_user", limit=10, window_seconds=60):
                return (
                    render_template(
                        "create_user.html",
                        error="Too many account creation attempts. Please try again later.",
                    ),
                    429,
                )

            username = (request.form.get("username") or "").strip()
            password = request.form.get("password") or ""

            if not username or not password:
                return (
                    render_template(
                        "create_user.html",
                        error="Username and password are required.",
                        username=username,
                    ),
                    400,
                )

            if not USERNAME_RE.match(username):
                return (
                    render_template(
                        "create_user.html",
                        error="Username must be 3-32 characters and contain only letters, numbers, '.', '_', or '-'.",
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

            db = get_db()
            try:
                password_hash = ph.hash(password)
                db.execute(
                    "INSERT INTO users (username, password_hash, role) VALUES (?, ?, 'user')",
                    (username, password_hash),
                )
                db.commit()
            except sqlite3.IntegrityError:
                return (
                    render_template(
                        "create_user.html",
                        error="That username is already taken.",
                        username=username,
                    ),
                    409,
                )

            return render_template(
                "create_user.html",
                success=f"Account '{username}' created successfully. You can now log in.",
            )

        return render_template("create_user.html")

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if request.method == "POST":
            if check_rate_limit("login", limit=10, window_seconds=60):
                return (
                    render_template(
                        "login.html",
                        error="Too many login attempts. Please try again later.",
                    ),
                    429,
                )

            username = (request.form.get("username") or "").strip()
            password = request.form.get("password") or ""

            db = get_db()
            user = db.execute(
                "SELECT id, username, password_hash, role FROM users WHERE username = ?",
                (username,),
            ).fetchone()

            if user and user["role"] == "user" and verify_password(user["password_hash"], password):
                if ph.check_needs_rehash(user["password_hash"]):
                    db.execute(
                        "UPDATE users SET password_hash = ? WHERE id = ?",
                        (ph.hash(password), user["id"]),
                    )
                    db.commit()
                session.clear()
                session.permanent = True
                session["user_id"] = user["id"]
                session["username"] = user["username"]
                session["role"] = user["role"]
                return redirect(url_for("user"))

            return (
                render_template(
                    "login.html",
                    error="Wrong username or password",
                    username=username,
                ),
                401,
            )

        return render_template("login.html")

    @app.route("/admin_login", methods=["GET", "POST"])
    def admin_login():
        if request.method == "POST":
            if check_rate_limit("admin_login", limit=10, window_seconds=60):
                return (
                    render_template(
                        "admin_login.html",
                        error="Too many login attempts. Please try again later.",
                    ),
                    429,
                )

            username = (request.form.get("username") or "").strip()
            password = request.form.get("password") or ""

            db = get_db()
            user = db.execute(
                "SELECT id, username, password_hash, role FROM users WHERE username = ?",
                (username,),
            ).fetchone()

            if user and user["role"] == "admin" and verify_password(user["password_hash"], password):
                if ph.check_needs_rehash(user["password_hash"]):
                    db.execute(
                        "UPDATE users SET password_hash = ? WHERE id = ?",
                        (ph.hash(password), user["id"]),
                    )
                    db.commit()
                session.clear()
                session.permanent = True
                session["user_id"] = user["id"]
                session["username"] = user["username"]
                session["role"] = user["role"]
                return redirect(url_for("admin"))

            return (
                render_template(
                    "admin_login.html",
                    error="Wrong username or password",
                    username=username,
                ),
                401,
            )

        return render_template("admin_login.html")

    @app.route("/user", methods=["GET"])
    @login_required
    def user():
        return render_template("user.html", username=g.user["username"], user=g.user)

    @app.route("/admin", methods=["GET"])
    @admin_required
    def admin():
        db = get_db()
        users = db.execute(
            "SELECT id, username, role, created_at FROM users ORDER BY role ASC, username ASC"
        ).fetchall()
        return render_template("admin.html", username=g.user["username"], users=users)

    @app.route("/admin/reset_password", methods=["GET", "POST"])
    @admin_required
    def reset_password():
        db = get_db()
        user_list = db.execute(
            "SELECT username FROM users WHERE role = 'user' ORDER BY username ASC"
        ).fetchall()

        if request.method == "POST":
            target_username = (request.form.get("username") or "").strip()
            new_password = request.form.get("password") or ""

            if not target_username or not new_password:
                return (
                    render_template(
                        "admin_reset.html",
                        error="Username and new password are required.",
                        users=user_list,
                        target_username=target_username,
                    ),
                    400,
                )

            if len(new_password) < MIN_PASSWORD_LENGTH:
                return (
                    render_template(
                        "admin_reset.html",
                        error=f"New password must be at least {MIN_PASSWORD_LENGTH} characters long.",
                        users=user_list,
                        target_username=target_username,
                    ),
                    400,
                )

            target_user = db.execute(
                "SELECT id, username, role FROM users WHERE username = ?",
                (target_username,),
            ).fetchone()

            if target_user is None or target_user["role"] != "user":
                return (
                    render_template(
                        "admin_reset.html",
                        error=f"User '{target_username}' not found.",
                        users=user_list,
                        target_username=target_username,
                    ),
                    404,
                )

            new_hash = ph.hash(new_password)
            db.execute(
                "UPDATE users SET password_hash = ? WHERE id = ?",
                (new_hash, target_user["id"]),
            )
            db.commit()

            return render_template(
                "admin_reset.html",
                success=f"Password for '{target_username}' has been reset successfully.",
                users=user_list,
            )

        return render_template("admin_reset.html", users=user_list)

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
                title="Invalid Request",
                message="Your form session expired or the security token was invalid. Please go back and try again.",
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

    with app.app_context():
        init_db()

    return app


app = create_app()

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=int(os.environ.get("PORT", "5000")), debug=False)
