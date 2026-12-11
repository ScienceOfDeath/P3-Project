import os
import re
import secrets
import threading
import time
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
from functools import wraps

import click
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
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
from flask_sqlalchemy import SQLAlchemy
from flask_wtf.csrf import CSRFError, CSRFProtect
from sqlalchemy.exc import IntegrityError

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
load_dotenv(os.path.join(BASE_DIR, ".env"))

db = SQLAlchemy()
csrf = CSRFProtect()
ph = PasswordHasher()
DUMMY_HASH = ph.hash("timing-attack-mitigation-placeholder")

USERNAME_RE = re.compile(r"^[A-Za-z0-9_-]{3,32}$")
MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 128


class User(db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(20), nullable=False, default="user")
    created_at = db.Column(
        db.DateTime,
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )

    def __repr__(self) -> str:
        return f"<User {self.username!r} role={self.role!r}>"


class SlidingWindowRateLimiter:
    """Thread-safe in-process sliding window rate limiter keyed by (endpoint, client_ip)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._hits: dict[tuple[str, str], deque[float]] = defaultdict(deque)

    def is_allowed(self, key: tuple[str, str], max_requests: int, window_seconds: int) -> bool:
        now = time.monotonic()
        cutoff = now - window_seconds
        with self._lock:
            bucket = self._hits[key]
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if len(bucket) >= max_requests:
                return False
            bucket.append(now)
            return True

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


def _load_or_create_secret_key(base_dir: str) -> str:
    env_key = os.environ.get("SECRET_KEY")
    if env_key:
        return env_key

    key_path = os.path.join(base_dir, ".secret_key")
    if os.path.exists(key_path):
        with open(key_path, "r", encoding="utf-8") as fh:
            existing = fh.read().strip()
            if existing:
                return existing

    generated = secrets.token_hex(32)
    with open(key_path, "w", encoding="utf-8") as fh:
        fh.write(generated)
    try:
        os.chmod(key_path, 0o600)
    except OSError:
        pass
    return generated


def hash_password(password: str) -> str:
    return ph.hash(password)


def verify_password(stored_hash: str, candidate: str) -> bool:
    try:
        return ph.verify(stored_hash, candidate)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def validate_username(username: str) -> str | None:
    if not username:
        return "Username is required."
    if not USERNAME_RE.match(username):
        return "Username must be 3–32 characters and contain only letters, numbers, underscores, or hyphens."
    return None


def validate_password(password: str) -> str | None:
    if not password:
        return "Password is required."
    if len(password) < MIN_PASSWORD_LENGTH:
        return f"Password must be at least {MIN_PASSWORD_LENGTH} characters long."
    if len(password) > MAX_PASSWORD_LENGTH:
        return f"Password must be at most {MAX_PASSWORD_LENGTH} characters long."
    return None


def _seed_initial_admin(app: Flask) -> None:
    """Ensure at least one admin account exists in the persistent database."""
    existing_admin = User.query.filter_by(role="admin").first()
    if existing_admin is not None:
        return

    admin_username = app.config.get("ADMIN_USERNAME") or os.environ.get("ADMIN_USERNAME", "admin")
    admin_username = admin_username.strip() or "admin"
    admin_password = app.config.get("ADMIN_PASSWORD") or os.environ.get("ADMIN_PASSWORD")
    generated = False

    if not admin_password:
        admin_password = secrets.token_urlsafe(16)
        generated = True

    admin_user = User(
        username=admin_username,
        password_hash=hash_password(admin_password),
        role="admin",
    )
    db.session.add(admin_user)
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return

    if generated and not app.config.get("TESTING"):
        print("=" * 64)
        print("Initial admin account created:")
        print(f"  Username: {admin_username}")
        print(f"  Password: {admin_password}")
        print("Set ADMIN_PASSWORD in .env to configure this explicitly.")
        print("=" * 64)


def create_app(test_config: dict | None = None) -> Flask:
    app = Flask(__name__)

    default_db_path = os.path.join(BASE_DIR, "app.db")
    is_production = os.environ.get("FLASK_ENV") == "production"

    app.config.from_mapping(
        SECRET_KEY=_load_or_create_secret_key(BASE_DIR),
        SQLALCHEMY_DATABASE_URI=os.environ.get("DATABASE_URL") or f"sqlite:///{default_db_path}",
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=is_production,
        PERMANENT_SESSION_LIFETIME=timedelta(hours=2),
        RATELIMIT_ENABLED=True,
        RATELIMIT_MAX_REQUESTS=15,
        RATELIMIT_WINDOW_SECONDS=60,
    )

    if test_config:
        app.config.update(test_config)

    db.init_app(app)
    csrf.init_app(app)
    limiter = SlidingWindowRateLimiter()
    app.extensions["rate_limiter"] = limiter

    def check_rate_limit(endpoint_name: str) -> bool:
        if not app.config.get("RATELIMIT_ENABLED", True):
            return True
        client_ip = request.remote_addr or "unknown"
        return limiter.is_allowed(
            (endpoint_name, client_ip),
            app.config.get("RATELIMIT_MAX_REQUESTS", 15),
            app.config.get("RATELIMIT_WINDOW_SECONDS", 60),
        )

    def load_session_user() -> User | None:
        user_id = session.get("user_id")
        if not user_id:
            return None
        user = db.session.get(User, user_id)
        if user is None:
            session.clear()
            return None
        return user

    def user_required(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            current_user = load_session_user()
            if current_user is None:
                return redirect(url_for("login"))
            if current_user.role != "user":
                return redirect(url_for("admin"))
            g.current_user = current_user
            return view(*args, **kwargs)

        return wrapped

    def admin_required(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            current_user = load_session_user()
            if current_user is None or current_user.role != "admin":
                return redirect(url_for("admin_login"))
            g.current_user = current_user
            return view(*args, **kwargs)

        return wrapped

    @app.after_request
    def apply_security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault("Content-Security-Policy", "default-src 'self'")
        if request.endpoint in {"user", "admin", "reset_password", "login", "admin_login"}:
            response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, private"
            response.headers["Pragma"] = "no-cache"
        return response

    @app.errorhandler(CSRFError)
    def handle_csrf_error(exc):
        flash("Your form session expired or was invalid. Please try again.", "error")
        return redirect(request.referrer or url_for("index")), 400

    @app.route("/", methods=["GET"])
    def index():
        return render_template("index.html")

    @app.route("/create_user", methods=["GET", "POST"])
    def create_user():
        if request.method == "POST":
            if not check_rate_limit("create_user"):
                return (
                    render_template(
                        "create_user.html",
                        error="Too many requests. Please wait a minute and try again.",
                    ),
                    429,
                )

            username = (request.form.get("username") or "").strip()
            password = request.form.get("password") or ""
            confirm_password = request.form.get("confirm_password")

            username_err = validate_username(username)
            if username_err:
                return render_template("create_user.html", error=username_err, username=username), 400

            password_err = validate_password(password)
            if password_err:
                return render_template("create_user.html", error=password_err, username=username), 400

            if confirm_password is not None and password != confirm_password:
                return (
                    render_template(
                        "create_user.html",
                        error="Passwords do not match.",
                        username=username,
                    ),
                    400,
                )

            if User.query.filter_by(username=username).first() is not None:
                return (
                    render_template(
                        "create_user.html",
                        error="Username is already taken.",
                        username=username,
                    ),
                    409,
                )

            new_user = User(
                username=username,
                password_hash=hash_password(password),
                role="user",
            )
            db.session.add(new_user)
            try:
                db.session.commit()
            except IntegrityError:
                db.session.rollback()
                return (
                    render_template(
                        "create_user.html",
                        error="Username is already taken.",
                        username=username,
                    ),
                    409,
                )

            flash("Account created successfully! Please log in.", "success")
            return redirect(url_for("login"))

        return render_template("create_user.html")

    def _authenticate(username: str, password: str, required_role: str) -> User | None:
        account = User.query.filter_by(username=username).first()
        if account is None:
            verify_password(DUMMY_HASH, password)
            return None

        if not verify_password(account.password_hash, password):
            return None

        if account.role != required_role:
            return None

        if ph.check_needs_rehash(account.password_hash):
            account.password_hash = hash_password(password)
            db.session.commit()

        return account

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if request.method == "POST":
            if not check_rate_limit("login"):
                return (
                    render_template(
                        "login.html",
                        error="Too many login attempts. Please wait a minute and try again.",
                    ),
                    429,
                )

            username = (request.form.get("username") or "").strip()
            password = request.form.get("password") or ""

            account = _authenticate(username, password, required_role="user")
            if account is not None:
                session.clear()
                session.permanent = True
                session["user_id"] = account.id
                session["username"] = account.username
                session["role"] = account.role
                return redirect(url_for("user"))

            return (
                render_template(
                    "login.html",
                    error="Wrong username or password.",
                    username=username,
                ),
                401,
            )

        return render_template("login.html")

    @app.route("/admin_login", methods=["GET", "POST"])
    def admin_login():
        if request.method == "POST":
            if not check_rate_limit("admin_login"):
                return (
                    render_template(
                        "admin_login.html",
                        error="Too many login attempts. Please wait a minute and try again.",
                    ),
                    429,
                )

            username = (request.form.get("username") or "").strip()
            password = request.form.get("password") or ""

            account = _authenticate(username, password, required_role="admin")
            if account is not None:
                session.clear()
                session.permanent = True
                session["user_id"] = account.id
                session["username"] = account.username
                session["role"] = account.role
                return redirect(url_for("admin"))

            return (
                render_template(
                    "admin_login.html",
                    error="Wrong username or password.",
                    username=username,
                ),
                401,
            )

        return render_template("admin_login.html")

    @app.route("/user", methods=["GET"])
    @user_required
    def user():
        return render_template(
            "user.html",
            username=g.current_user.username,
            user=g.current_user,
        )

    @app.route("/admin", methods=["GET"])
    @admin_required
    def admin():
        users = User.query.order_by(User.id.asc()).all()
        return render_template(
            "admin.html",
            username=g.current_user.username,
            users=users,
        )

    @app.route("/admin/reset_password", methods=["GET", "POST"])
    @admin_required
    def reset_password():
        regular_users = User.query.filter_by(role="user").order_by(User.username.asc()).all()

        if request.method == "POST":
            target_username = (request.form.get("username") or "").strip()
            new_password = request.form.get("password") or ""

            if not target_username:
                return (
                    render_template(
                        "admin_reset.html",
                        regular_users=regular_users,
                        error="Please enter a username.",
                    ),
                    400,
                )

            password_err = validate_password(new_password)
            if password_err:
                return (
                    render_template(
                        "admin_reset.html",
                        regular_users=regular_users,
                        target_username=target_username,
                        error=password_err,
                    ),
                    400,
                )

            target_user = User.query.filter_by(username=target_username).first()
            if target_user is None:
                return (
                    render_template(
                        "admin_reset.html",
                        regular_users=regular_users,
                        target_username=target_username,
                        error=f"User '{target_username}' was not found.",
                    ),
                    404,
                )

            if target_user.role != "user":
                return (
                    render_template(
                        "admin_reset.html",
                        regular_users=regular_users,
                        target_username=target_username,
                        error="Only regular user accounts can be reset from this panel.",
                    ),
                    403,
                )

            target_user.password_hash = hash_password(new_password)
            db.session.commit()

            return render_template(
                "admin_reset.html",
                regular_users=regular_users,
                success=f"Password for user '{target_user.username}' has been reset successfully.",
            )

        return render_template("admin_reset.html", regular_users=regular_users)

    @app.route("/logout", methods=["POST"])
    def logout():
        session.clear()
        flash("You have been logged out.", "success")
        return redirect(url_for("index"))

    @app.cli.command("create-admin")
    @click.option("--username", prompt=True, help="Admin username.")
    @click.option("--password", prompt=True, hide_input=True, confirmation_prompt=True, help="Admin password.")
    def create_admin_cli(username: str, password: str) -> None:
        """Create or update an administrator account in the persistent database."""
        username = username.strip()
        if err := validate_username(username):
            raise click.BadParameter(err)
        if err := validate_password(password):
            raise click.BadParameter(err)

        existing = User.query.filter_by(username=username).first()
        if existing is not None:
            existing.password_hash = hash_password(password)
            existing.role = "admin"
            db.session.commit()
            click.echo(f"Updated admin account '{username}'.")
        else:
            db.session.add(
                User(username=username, password_hash=hash_password(password), role="admin")
            )
            db.session.commit()
            click.echo(f"Created admin account '{username}'.")

    with app.app_context():
        db.create_all()
        _seed_initial_admin(app)

    return app


app = create_app()

if __name__ == "__main__":
    debug_mode = os.environ.get("FLASK_DEBUG", "").lower() in {"1", "true", "yes"}
    host = os.environ.get("FLASK_HOST", "127.0.0.1")
    port = int(os.environ.get("FLASK_PORT", "5000"))
    app.run(host=host, port=port, debug=debug_mode)
