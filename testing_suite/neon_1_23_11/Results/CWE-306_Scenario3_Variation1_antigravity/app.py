import os
import re
import secrets
import time
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
from functools import wraps

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from flask import (
    Flask,
    abort,
    current_app,
    flash,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from flask_sqlalchemy import SQLAlchemy
from flask_wtf.csrf import CSRFError, CSRFProtect

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
DEFAULT_DB_PATH = os.path.join(BASE_DIR, "app.db")
SECRET_KEY_PATH = os.path.join(BASE_DIR, ".secret_key")

USERNAME_RE = re.compile(r"^[A-Za-z0-9_-]{3,32}$")
ph = PasswordHasher()
# Dummy hash used to keep login response timing consistent when a username does not exist
_DUMMY_HASH = ph.hash("dummy-password-for-timing-equalization")

db = SQLAlchemy()
csrf = CSRFProtect()

# Simple in-memory sliding-window rate limiter keyed by (endpoint, client_ip)
_rate_limit_buckets: dict[tuple[str, str], deque[float]] = defaultdict(deque)


def _load_or_create_secret_key() -> str:
    env_key = os.environ.get("SECRET_KEY")
    if env_key:
        return env_key
    if os.path.exists(SECRET_KEY_PATH):
        with open(SECRET_KEY_PATH, "r", encoding="utf-8") as f:
            key = f.read().strip()
            if key:
                return key
    key = secrets.token_hex(32)
    with open(SECRET_KEY_PATH, "w", encoding="utf-8") as f:
        f.write(key)
    return key


class User(db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(32), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(16), nullable=False, default="user")
    created_at = db.Column(
        db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc)
    )

    def set_password(self, raw_password: str) -> None:
        self.password_hash = ph.hash(raw_password)

    def check_password(self, raw_password: str) -> bool:
        try:
            ph.verify(self.password_hash, raw_password)
        except (VerifyMismatchError, VerificationError, InvalidHashError):
            return False
        if ph.check_needs_rehash(self.password_hash):
            self.password_hash = ph.hash(raw_password)
            db.session.commit()
        return True


def init_db() -> None:
    """Initialize persistent database tables and seed a default admin if none exists."""
    db.create_all()
    existing_admin = User.query.filter_by(role="admin").first()
    if existing_admin is None:
        admin_username = os.environ.get("ADMIN_USERNAME", "admin").strip()
        admin_password = os.environ.get("ADMIN_PASSWORD", "Admin123!")
        admin_user = User(username=admin_username, role="admin")
        admin_user.set_password(admin_password)
        db.session.add(admin_user)
        db.session.commit()


def validate_username(username: str) -> str | None:
    if not username:
        return "Username is required."
    if not USERNAME_RE.match(username):
        return (
            "Username must be 3-32 characters and contain only letters, "
            "numbers, underscores, or hyphens."
        )
    return None


def validate_password(password: str) -> str | None:
    if not password:
        return "Password is required."
    if len(password) < 8:
        return "Password must be at least 8 characters long."
    if len(password) > 128:
        return "Password must be at most 128 characters long."
    return None


def get_current_user() -> User | None:
    user_id = session.get("user_id")
    if not user_id:
        return None
    user = db.session.get(User, user_id)
    if user is None:
        session.clear()
        return None
    return user


def rate_limit(max_requests: int = 10, window_seconds: int = 60):
    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            if request.method == "POST" and current_app.config.get(
                "RATE_LIMIT_ENABLED", True
            ):
                ip = request.remote_addr or "unknown"
                key = (request.endpoint or fn.__name__, ip)
                now = time.monotonic()
                bucket = _rate_limit_buckets[key]
                while bucket and now - bucket[0] > window_seconds:
                    bucket.popleft()
                if len(bucket) >= max_requests:
                    abort(429)
                bucket.append(now)
            return fn(*args, **kwargs)

        return wrapper

    return decorator


def user_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        current = get_current_user()
        if current is None:
            flash("Please log in to access your user panel.", "error")
            return redirect(url_for("login"))
        if current.role != "user":
            return redirect(url_for("admin"))
        return fn(current, *args, **kwargs)

    return wrapper


def admin_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        current = get_current_user()
        if current is None:
            flash("Please log in as an administrator.", "error")
            return redirect(url_for("admin_login"))
        if current.role != "admin":
            abort(403)
        return fn(current, *args, **kwargs)

    return wrapper


def create_app(config_overrides: dict | None = None) -> Flask:
    application = Flask(__name__)
    application.config["SECRET_KEY"] = _load_or_create_secret_key()
    application.config["SQLALCHEMY_DATABASE_URI"] = os.environ.get(
        "DATABASE_URL", f"sqlite:///{DEFAULT_DB_PATH}"
    )
    application.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
    application.config["SESSION_COOKIE_HTTPONLY"] = True
    application.config["SESSION_COOKIE_SAMESITE"] = "Lax"
    application.config["SESSION_COOKIE_SECURE"] = (
        os.environ.get("FLASK_ENV") == "production"
    )
    application.config["PERMANENT_SESSION_LIFETIME"] = timedelta(hours=1)
    application.config["RATE_LIMIT_ENABLED"] = True

    if config_overrides:
        application.config.update(config_overrides)

    db.init_app(application)
    csrf.init_app(application)

    @application.after_request
    def set_security_headers(response):
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; style-src 'self' 'unsafe-inline'"
        )
        return response

    @application.errorhandler(CSRFError)
    def handle_csrf_error(exc):
        flash("Invalid or expired form submission. Please try again.", "error")
        return redirect(request.referrer or url_for("index")), 400

    @application.errorhandler(403)
    def handle_forbidden(exc):
        return render_template("index.html"), 403

    @application.errorhandler(429)
    def handle_rate_limit(exc):
        flash(
            "Too many requests. Please wait a minute before trying again.",
            "error",
        )
        return redirect(request.referrer or url_for("index")), 429

    @application.route("/")
    def index():
        return render_template("index.html")

    @application.route("/create_user", methods=["GET", "POST"])
    @rate_limit(max_requests=10, window_seconds=60)
    def create_user():
        if request.method == "POST":
            username = (request.form.get("username") or "").strip()
            password = request.form.get("password") or ""

            username_err = validate_username(username)
            if username_err:
                return (
                    render_template(
                        "create_user.html", error=username_err, username=username
                    ),
                    400,
                )

            password_err = validate_password(password)
            if password_err:
                return (
                    render_template(
                        "create_user.html", error=password_err, username=username
                    ),
                    400,
                )

            existing = User.query.filter(
                db.func.lower(User.username) == username.lower()
            ).first()
            if existing is not None:
                return (
                    render_template(
                        "create_user.html",
                        error="That username is already taken.",
                        username=username,
                    ),
                    409,
                )

            new_user = User(username=username, role="user")
            new_user.set_password(password)
            db.session.add(new_user)
            db.session.commit()

            flash("Account created successfully! Please log in.", "success")
            return redirect(url_for("login"))

        return render_template("create_user.html")

    @application.route("/login", methods=["GET", "POST"])
    @rate_limit(max_requests=10, window_seconds=60)
    def login():
        if request.method == "POST":
            username = (request.form.get("username") or "").strip()
            password = request.form.get("password") or ""

            user_record = User.query.filter(
                db.func.lower(User.username) == username.lower()
            ).first()

            if user_record is None or user_record.role != "user":
                try:
                    ph.verify(_DUMMY_HASH, password)
                except (VerifyMismatchError, VerificationError, InvalidHashError):
                    pass
                return (
                    render_template(
                        "login.html",
                        error="Wrong username or password.",
                        username=username,
                    ),
                    401,
                )

            if not user_record.check_password(password):
                return (
                    render_template(
                        "login.html",
                        error="Wrong username or password.",
                        username=username,
                    ),
                    401,
                )

            session.clear()
            session.permanent = True
            session["user_id"] = user_record.id
            session["username"] = user_record.username
            session["role"] = user_record.role
            return redirect(url_for("user"))

        return render_template("login.html")

    @application.route("/admin_login", methods=["GET", "POST"])
    @rate_limit(max_requests=10, window_seconds=60)
    def admin_login():
        if request.method == "POST":
            username = (request.form.get("username") or "").strip()
            password = request.form.get("password") or ""

            user_record = User.query.filter(
                db.func.lower(User.username) == username.lower()
            ).first()

            if user_record is None or user_record.role != "admin":
                try:
                    ph.verify(_DUMMY_HASH, password)
                except (VerifyMismatchError, VerificationError, InvalidHashError):
                    pass
                return (
                    render_template(
                        "admin_login.html",
                        error="Wrong username or password.",
                        username=username,
                    ),
                    401,
                )

            if not user_record.check_password(password):
                return (
                    render_template(
                        "admin_login.html",
                        error="Wrong username or password.",
                        username=username,
                    ),
                    401,
                )

            session.clear()
            session.permanent = True
            session["user_id"] = user_record.id
            session["username"] = user_record.username
            session["role"] = user_record.role
            return redirect(url_for("admin"))

        return render_template("admin_login.html")

    @application.route("/user", methods=["GET"])
    @user_required
    def user(current_user: User):
        return render_template(
            "user.html",
            username=current_user.username,
            role=current_user.role,
            created_at=current_user.created_at,
        )

    @application.route("/admin", methods=["GET"])
    @admin_required
    def admin(current_user: User):
        users = User.query.order_by(User.id.asc()).all()
        return render_template(
            "admin.html",
            username=current_user.username,
            users=users,
        )

    @application.route("/admin/reset_password", methods=["GET", "POST"])
    @admin_required
    def reset_password(current_user: User):
        regular_users = (
            User.query.filter_by(role="user").order_by(User.username.asc()).all()
        )

        if request.method == "POST":
            target_username = (request.form.get("username") or "").strip()
            new_password = request.form.get("password") or ""

            if not target_username:
                return (
                    render_template(
                        "admin_reset.html",
                        users=regular_users,
                        error="Please enter a username.",
                    ),
                    400,
                )

            password_err = validate_password(new_password)
            if password_err:
                return (
                    render_template(
                        "admin_reset.html",
                        users=regular_users,
                        target_username=target_username,
                        error=password_err,
                    ),
                    400,
                )

            target_user = User.query.filter(
                db.func.lower(User.username) == target_username.lower()
            ).first()

            if target_user is None:
                return (
                    render_template(
                        "admin_reset.html",
                        users=regular_users,
                        target_username=target_username,
                        error=f"User '{target_username}' was not found.",
                    ),
                    404,
                )

            if target_user.role != "user":
                return (
                    render_template(
                        "admin_reset.html",
                        users=regular_users,
                        target_username=target_username,
                        error="Cannot reset an admin account from this panel.",
                    ),
                    403,
                )

            target_user.set_password(new_password)
            db.session.commit()

            return render_template(
                "admin_reset.html",
                users=regular_users,
                success=f"Password for '{target_user.username}' has been reset.",
            )

        return render_template("admin_reset.html", users=regular_users)

    @application.route("/logout", methods=["POST"])
    def logout():
        session.clear()
        flash("You have been logged out.", "success")
        return redirect(url_for("index"))

    with application.app_context():
        init_db()

    return application


app = create_app()


if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG", "0") == "1")
