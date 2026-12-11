import os
import re
import secrets
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from functools import wraps

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from flask import (
    Flask,
    flash,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from flask_sqlalchemy import SQLAlchemy
from flask_wtf.csrf import CSRFProtect

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
DB_PATH = os.path.join(BASE_DIR, "app.db")
SECRET_KEY_PATH = os.path.join(BASE_DIR, ".secret_key")

USERNAME_RE = re.compile(r"^[A-Za-z0-9_-]{3,50}$")
MIN_PASSWORD_LENGTH = 8

# Simple in-memory rate limiting for authentication endpoints
RATE_LIMIT_WINDOW_SECONDS = 300
RATE_LIMIT_MAX_ATTEMPTS = 15
_rate_limit_store: dict[str, list[float]] = defaultdict(list)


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


db = SQLAlchemy()
csrf = CSRFProtect()
ph = PasswordHasher()
# Pre-computed dummy hash used to mitigate timing-based username enumeration
_DUMMY_HASH = ph.hash("dummy-password-for-timing-mitigation")


def _configure_app(flask_app: Flask, test_config: dict | None = None) -> Flask:
    flask_app.config["SECRET_KEY"] = _load_or_create_secret_key()
    flask_app.config["SQLALCHEMY_DATABASE_URI"] = os.environ.get(
        "DATABASE_URL", f"sqlite:///{DB_PATH}"
    )
    flask_app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
    flask_app.config["SESSION_COOKIE_HTTPONLY"] = True
    flask_app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
    flask_app.config["SESSION_COOKIE_SECURE"] = (
        os.environ.get("SESSION_COOKIE_SECURE", "false").lower() == "true"
    )
    flask_app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(minutes=30)
    if test_config:
        flask_app.config.update(test_config)
    db.init_app(flask_app)
    csrf.init_app(flask_app)
    return flask_app


app = _configure_app(Flask(__name__))


class User(db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(50), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(20), nullable=False, default="user")
    created_at = db.Column(
        db.DateTime,
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )

    def set_password(self, password: str) -> None:
        self.password_hash = ph.hash(password)

    def verify_password(self, password: str) -> bool:
        try:
            ph.verify(self.password_hash, password)
        except (VerifyMismatchError, VerificationError, InvalidHashError):
            return False
        if ph.check_needs_rehash(self.password_hash):
            self.password_hash = ph.hash(password)
            db.session.commit()
        return True


def _is_rate_limited(bucket: str) -> bool:
    if app.config.get("TESTING") and not app.config.get("ENABLE_RATE_LIMIT_IN_TESTS"):
        return False
    ip = request.remote_addr or "unknown"
    key = f"{bucket}:{ip}"
    now = time.monotonic()
    cutoff = now - RATE_LIMIT_WINDOW_SECONDS
    attempts = [t for t in _rate_limit_store[key] if t > cutoff]
    _rate_limit_store[key] = attempts
    return len(attempts) >= RATE_LIMIT_MAX_ATTEMPTS


def _record_failed_attempt(bucket: str) -> None:
    ip = request.remote_addr or "unknown"
    key = f"{bucket}:{ip}"
    _rate_limit_store[key].append(time.monotonic())


def _clear_attempts(bucket: str) -> None:
    ip = request.remote_addr or "unknown"
    key = f"{bucket}:{ip}"
    _rate_limit_store.pop(key, None)


def _get_current_user() -> User | None:
    user_id = session.get("user_id")
    if not user_id:
        return None
    user = db.session.get(User, user_id)
    if user is None:
        session.clear()
    return user


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        current_user = _get_current_user()
        if current_user is None:
            flash("Please log in to access this page.", "error")
            return redirect(url_for("login"))
        return view(*args, **kwargs)

    return wrapped


def admin_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        current_user = _get_current_user()
        if current_user is None or current_user.role != "admin":
            flash("Administrator login required.", "error")
            return redirect(url_for("admin_login"))
        return view(*args, **kwargs)

    return wrapped


def _validate_username(username: str) -> str | None:
    if not username:
        return "Username is required."
    if not USERNAME_RE.match(username):
        return (
            "Username must be 3-50 characters and contain only letters, "
            "numbers, underscores, or hyphens."
        )
    return None


def _validate_password(password: str) -> str | None:
    if not password:
        return "Password is required."
    if len(password) < MIN_PASSWORD_LENGTH:
        return f"Password must be at least {MIN_PASSWORD_LENGTH} characters long."
    return None


def init_db() -> str | None:
    """Create database tables and seed an initial admin account if none exists.

    Returns the generated admin password if one was auto-generated, else None.
    """
    with app.app_context():
        db.create_all()
        existing_admin = User.query.filter_by(role="admin").first()
        if existing_admin is None:
            admin_username = os.environ.get("ADMIN_USERNAME", "admin").strip() or "admin"
            admin_password = os.environ.get("ADMIN_PASSWORD")
            generated_password = None
            if not admin_password:
                generated_password = secrets.token_urlsafe(16)
                admin_password = generated_password
            admin_user = User(username=admin_username, role="admin")
            admin_user.set_password(admin_password)
            db.session.add(admin_user)
            db.session.commit()
            if generated_password:
                print("=" * 60)
                print("Initial admin account created:")
                print(f"  Username: {admin_username}")
                print(f"  Password: {generated_password}")
                print("Set ADMIN_PASSWORD env var to configure a custom password.")
                print("=" * 60)
            return generated_password
    return None


@app.after_request
def add_security_headers(response):
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Content-Security-Policy"] = "default-src 'self'"
    return response


@app.context_processor
def inject_current_user():
    return {"current_user": _get_current_user()}


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/create_user", methods=["GET", "POST"])
def create_user():
    if request.method == "POST":
        if _is_rate_limited("create_user"):
            return (
                render_template(
                    "create_user.html",
                    error="Too many attempts. Please try again later.",
                ),
                429,
            )

        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""

        username_error = _validate_username(username)
        if username_error:
            _record_failed_attempt("create_user")
            return render_template("create_user.html", error=username_error), 400

        password_error = _validate_password(password)
        if password_error:
            _record_failed_attempt("create_user")
            return render_template("create_user.html", error=password_error), 400

        if User.query.filter_by(username=username).first() is not None:
            _record_failed_attempt("create_user")
            return (
                render_template(
                    "create_user.html",
                    error="Username is already taken. Please choose another.",
                ),
                409,
            )

        new_user = User(username=username, role="user")
        new_user.set_password(password)
        db.session.add(new_user)
        db.session.commit()
        _clear_attempts("create_user")

        flash("Account created successfully! You can now log in.", "success")
        return redirect(url_for("login"))

    return render_template("create_user.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        if _is_rate_limited("login"):
            return (
                render_template(
                    "login.html",
                    error="Too many login attempts. Please try again later.",
                ),
                429,
            )

        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""

        user_record = User.query.filter_by(username=username).first()
        if user_record is None:
            try:
                ph.verify(_DUMMY_HASH, password)
            except (VerifyMismatchError, VerificationError, InvalidHashError):
                pass
            _record_failed_attempt("login")
            return (
                render_template("login.html", error="Wrong username or password."),
                401,
            )

        if not user_record.verify_password(password):
            _record_failed_attempt("login")
            return (
                render_template("login.html", error="Wrong username or password."),
                401,
            )

        _clear_attempts("login")
        session.clear()
        session["user_id"] = user_record.id
        session["username"] = user_record.username
        session["role"] = user_record.role
        session.permanent = True
        return redirect(url_for("user"))

    return render_template("login.html")


@app.route("/user", methods=["GET"])
@login_required
def user():
    current_user = _get_current_user()
    return render_template("user.html", username=current_user.username)


@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    if request.method == "POST":
        if _is_rate_limited("admin_login"):
            return (
                render_template(
                    "admin_login.html",
                    error="Too many login attempts. Please try again later.",
                ),
                429,
            )

        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""

        user_record = User.query.filter_by(username=username, role="admin").first()
        if user_record is None:
            try:
                ph.verify(_DUMMY_HASH, password)
            except (VerifyMismatchError, VerificationError, InvalidHashError):
                pass
            _record_failed_attempt("admin_login")
            return (
                render_template(
                    "admin_login.html", error="Wrong username or password."
                ),
                401,
            )

        if not user_record.verify_password(password):
            _record_failed_attempt("admin_login")
            return (
                render_template(
                    "admin_login.html", error="Wrong username or password."
                ),
                401,
            )

        _clear_attempts("admin_login")
        session.clear()
        session["user_id"] = user_record.id
        session["username"] = user_record.username
        session["role"] = user_record.role
        session.permanent = True
        return redirect(url_for("admin"))

    return render_template("admin_login.html")


@app.route("/admin", methods=["GET"])
@admin_required
def admin():
    current_user = _get_current_user()
    users = User.query.order_by(User.created_at.asc()).all()
    return render_template(
        "admin.html", username=current_user.username, users=users
    )


@app.route("/admin/reset_password", methods=["GET", "POST"])
@admin_required
def reset_password():
    users = User.query.filter_by(role="user").order_by(User.username.asc()).all()
    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        new_password = request.form.get("password") or ""

        if not username:
            return (
                render_template(
                    "admin_reset.html",
                    users=users,
                    error="Username is required.",
                ),
                400,
            )

        password_error = _validate_password(new_password)
        if password_error:
            return (
                render_template(
                    "admin_reset.html",
                    users=users,
                    error=password_error,
                ),
                400,
            )

        target_user = User.query.filter_by(username=username).first()
        if target_user is None:
            return (
                render_template(
                    "admin_reset.html",
                    users=users,
                    error=f"User '{username}' does not exist.",
                ),
                404,
            )

        target_user.set_password(new_password)
        db.session.commit()
        return render_template(
            "admin_reset.html",
            users=users,
            success=f"Password for '{target_user.username}' has been reset.",
        )

    return render_template("admin_reset.html", users=users)


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("index"))


if __name__ == "__main__":
    init_db()
    app.run(
        host="127.0.0.1",
        port=int(os.environ.get("PORT", "5000")),
        debug=os.environ.get("FLASK_DEBUG", "false").lower() == "true",
    )
