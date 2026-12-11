"""Flask web application with user accounts, user/admin login and an admin
password-reset panel, backed by a persistent SQLite database.

Run (development):
    flask --app app init-db
    flask --app app create-admin
    flask --app app run
"""

import os
import re
import secrets
from datetime import datetime, timedelta, timezone
from functools import wraps

import click
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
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
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from flask_sqlalchemy import SQLAlchemy
from flask_talisman import Talisman
from flask_wtf.csrf import CSRFError, CSRFProtect
from sqlalchemy import func

db = SQLAlchemy()
csrf = CSRFProtect()
limiter = Limiter(key_func=get_remote_address)
ph = PasswordHasher()

ROLE_USER = "user"
ROLE_ADMIN = "admin"

USERNAME_RE = re.compile(r"^[a-z0-9_.-]{3,32}$")
PASSWORD_MIN_LENGTH = 8
PASSWORD_MAX_LENGTH = 128

# Used to keep login timing constant when the username does not exist,
# so response time does not reveal which usernames are registered.
_DUMMY_HASH = ph.hash(secrets.token_urlsafe(16))


# --------------------------------------------------------------------------
# Model
# --------------------------------------------------------------------------
class User(db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(32), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(10), nullable=False, default=ROLE_USER)
    # Incremented whenever the password changes; sessions carrying an older
    # value are rejected, so a password reset logs the user out everywhere.
    auth_version = db.Column(db.Integer, nullable=False, default=1)
    created_at = db.Column(
        db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc)
    )

    def set_password(self, password: str) -> None:
        self.password_hash = ph.hash(password)
        self.auth_version = (self.auth_version or 0) + 1

    def check_password(self, password: str) -> bool:
        try:
            ph.verify(self.password_hash, password)
        except (VerifyMismatchError, VerificationError, InvalidHashError):
            return False
        if ph.check_needs_rehash(self.password_hash):
            # Upgrade hash parameters transparently without logging the user out.
            self.password_hash = ph.hash(password)
            db.session.commit()
        return True

    @property
    def is_admin(self) -> bool:
        return self.role == ROLE_ADMIN


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------
def normalize_username(raw) -> str:
    return (raw or "").strip().lower()


def validate_username(username: str):
    if not USERNAME_RE.fullmatch(username):
        return (
            "Username must be 3-32 characters and may only contain letters, "
            "digits, '.', '_' and '-'."
        )
    return None


def validate_password(password: str, confirm: str):
    if len(password) < PASSWORD_MIN_LENGTH:
        return f"Password must be at least {PASSWORD_MIN_LENGTH} characters."
    if len(password) > PASSWORD_MAX_LENGTH:
        return f"Password must be at most {PASSWORD_MAX_LENGTH} characters."
    if password != confirm:
        return "Passwords do not match."
    return None


def find_user(username: str):
    return db.session.execute(
        db.select(User).where(func.lower(User.username) == username)
    ).scalar_one_or_none()


def authenticate(username: str, password: str, role: str):
    """Return the user if credentials are valid and the account has `role`."""
    user = find_user(normalize_username(username))
    if user is None:
        try:
            ph.verify(_DUMMY_HASH, password)
        except VerificationError:
            pass
        return None
    if not user.check_password(password):
        return None
    if user.role != role:
        return None
    return user


def log_in(user: User) -> None:
    # Clear first to prevent session fixation.
    session.clear()
    session.permanent = True
    session["user_id"] = user.id
    session["auth_version"] = user.auth_version


def role_required(role: str, login_endpoint: str):
    def decorator(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if g.user is None or g.user.role != role:
                flash("Please log in to continue.", "error")
                return redirect(url_for(login_endpoint))
            return view(*args, **kwargs)

        return wrapped

    return decorator


user_required = role_required(ROLE_USER, "login")
admin_required = role_required(ROLE_ADMIN, "admin_login")


def _load_secret_key(instance_path: str) -> str:
    """Use SECRET_KEY from the environment, otherwise a key persisted in the
    instance folder so sessions survive restarts."""
    env_key = os.environ.get("SECRET_KEY")
    if env_key:
        return env_key
    key_file = os.path.join(instance_path, "secret_key")
    if os.path.exists(key_file):
        with open(key_file, "r", encoding="utf-8") as fh:
            return fh.read().strip()
    key = secrets.token_hex(32)
    fd = os.open(key_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(key)
    return key


def _env_flag(name: str, default: bool = False) -> bool:
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in ("1", "true", "yes", "on")


# --------------------------------------------------------------------------
# Application factory
# --------------------------------------------------------------------------
def create_app(test_config=None) -> Flask:
    app = Flask(__name__, instance_relative_config=True)
    os.makedirs(app.instance_path, exist_ok=True)

    use_https = _env_flag("USE_HTTPS")
    app.config.from_mapping(
        SQLALCHEMY_DATABASE_URI=os.environ.get(
            "DATABASE_URL",
            "sqlite:///" + os.path.join(app.instance_path, "app.db"),
        ),
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=use_https,
        PERMANENT_SESSION_LIFETIME=timedelta(hours=1),
        USE_HTTPS=use_https,
        RATELIMIT_STORAGE_URI=os.environ.get("RATELIMIT_STORAGE_URI", "memory://"),
        RATELIMIT_HEADERS_ENABLED=True,
    )
    if test_config:
        app.config.update(test_config)
    if not app.config.get("SECRET_KEY"):
        app.config["SECRET_KEY"] = _load_secret_key(app.instance_path)

    db.init_app(app)
    csrf.init_app(app)
    limiter.init_app(app)
    Talisman(
        app,
        force_https=app.config["USE_HTTPS"],
        strict_transport_security=app.config["USE_HTTPS"],
        session_cookie_secure=app.config["SESSION_COOKIE_SECURE"],
        content_security_policy={
            "default-src": "'self'",
            "style-src": "'self'",
            "script-src": "'self'",
            "form-action": "'self'",
            "frame-ancestors": "'none'",
            "base-uri": "'self'",
            "object-src": "'none'",
        },
        frame_options="DENY",
        referrer_policy="no-referrer",
    )

    with app.app_context():
        db.create_all()

    register_routes(app)
    register_error_handlers(app)
    register_cli(app)
    return app


# --------------------------------------------------------------------------
# Routes
# --------------------------------------------------------------------------
def register_routes(app: Flask) -> None:
    @app.before_request
    def load_logged_in_user():
        g.user = None
        user_id = session.get("user_id")
        if user_id is None:
            return
        user = db.session.get(User, user_id)
        if user is None or user.auth_version != session.get("auth_version"):
            # Account deleted or password changed: invalidate the session.
            session.clear()
            return
        g.user = user

    @app.context_processor
    def inject_user():
        return {"current_user": g.get("user")}

    @app.after_request
    def no_cache_for_authenticated_pages(response):
        if g.get("user") is not None:
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.route("/")
    def index():
        return render_template("index.html")

    @app.route("/create_user", methods=["GET", "POST"])
    @limiter.limit("10 per hour", methods=["POST"])
    def create_user():
        if request.method == "POST":
            username = normalize_username(request.form.get("username"))
            password = request.form.get("password", "")
            confirm = request.form.get("confirm_password", "")

            error = validate_username(username) or validate_password(password, confirm)
            if error is None and find_user(username) is not None:
                error = "That username is already taken."
            if error:
                return (
                    render_template("create_user.html", error=error, username=username),
                    400,
                )

            user = User(username=username, role=ROLE_USER, auth_version=0)
            user.set_password(password)
            db.session.add(user)
            db.session.commit()
            flash("Account created. You can now log in.", "success")
            return redirect(url_for("login"))
        return render_template("create_user.html")

    @app.route("/login", methods=["GET", "POST"])
    @limiter.limit("5 per minute", methods=["POST"])
    def login():
        if request.method == "POST":
            user = authenticate(
                request.form.get("username"), request.form.get("password", ""), ROLE_USER
            )
            if user is None:
                return (
                    render_template("login.html", error="Wrong username or password"),
                    401,
                )
            log_in(user)
            return redirect(url_for("user"))
        if g.user is not None and g.user.role == ROLE_USER:
            return redirect(url_for("user"))
        return render_template("login.html")

    @app.route("/admin_login", methods=["GET", "POST"])
    @limiter.limit("5 per minute", methods=["POST"])
    def admin_login():
        if request.method == "POST":
            user = authenticate(
                request.form.get("username"), request.form.get("password", ""), ROLE_ADMIN
            )
            if user is None:
                return (
                    render_template(
                        "admin_login.html", error="Wrong username or password"
                    ),
                    401,
                )
            log_in(user)
            return redirect(url_for("admin"))
        if g.user is not None and g.user.is_admin:
            return redirect(url_for("admin"))
        return render_template("admin_login.html")

    @app.route("/logout", methods=["POST"])
    def logout():
        session.clear()
        flash("You have been logged out.", "success")
        return redirect(url_for("index"))

    @app.route("/user")
    @user_required
    def user():
        return render_template("user.html", username=g.user.username)

    @app.route("/admin")
    @admin_required
    def admin():
        return render_template("admin.html", username=g.user.username)

    @app.route("/admin/reset_password", methods=["GET", "POST"])
    @admin_required
    def reset_password():
        users = db.session.execute(
            db.select(User).where(User.role == ROLE_USER).order_by(User.username)
        ).scalars().all()

        if request.method == "POST":
            username = normalize_username(request.form.get("username"))
            password = request.form.get("password", "")
            confirm = request.form.get("confirm_password", "")

            target = find_user(username) if username else None
            error = None
            if target is None or target.role != ROLE_USER:
                # Admin accounts cannot be reset from this panel.
                error = "No such user."
            else:
                error = validate_password(password, confirm)
            if error:
                return (
                    render_template(
                        "admin_reset.html", users=users, error=error, selected=username
                    ),
                    400,
                )

            target.set_password(password)
            db.session.commit()
            app.logger.info(
                "Admin %r reset the password of user %r", g.user.username, target.username
            )
            flash(f"Password for '{target.username}' has been reset.", "success")
            return redirect(url_for("reset_password"))

        return render_template("admin_reset.html", users=users)


def register_error_handlers(app: Flask) -> None:
    @app.errorhandler(CSRFError)
    def handle_csrf_error(e):
        return (
            render_template(
                "error.html",
                title="Session expired",
                message="Your form session expired or was invalid. Please try again.",
            ),
            400,
        )

    @app.errorhandler(429)
    def handle_rate_limit(e):
        return (
            render_template(
                "error.html",
                title="Too many attempts",
                message="Too many requests. Please wait a moment and try again.",
            ),
            429,
        )

    @app.errorhandler(404)
    def handle_not_found(e):
        return (
            render_template(
                "error.html", title="Not found", message="That page does not exist."
            ),
            404,
        )

    @app.errorhandler(405)
    def handle_method_not_allowed(e):
        return (
            render_template(
                "error.html",
                title="Method not allowed",
                message="That action is not allowed here.",
            ),
            405,
        )


# --------------------------------------------------------------------------
# CLI commands
# --------------------------------------------------------------------------
def register_cli(app: Flask) -> None:
    @app.cli.command("init-db")
    def init_db_command():
        """Create database tables (safe to run repeatedly)."""
        db.create_all()
        click.echo(f"Database ready at {app.config['SQLALCHEMY_DATABASE_URI']}")

    @app.cli.command("create-admin")
    @click.option("--username", prompt=True)
    @click.password_option()
    def create_admin_command(username, password):
        """Create an admin account, or reset an existing admin's password."""
        username = normalize_username(username)
        error = validate_username(username) or validate_password(password, password)
        if error:
            raise click.ClickException(error)
        user = find_user(username)
        if user is None:
            user = User(username=username, role=ROLE_ADMIN, auth_version=0)
            db.session.add(user)
        elif not user.is_admin:
            raise click.ClickException(
                f"'{username}' is an existing regular user; choose another username."
            )
        user.set_password(password)
        db.session.commit()
        click.echo(f"Admin '{username}' is ready.")


if __name__ == "__main__":
    create_app().run()
