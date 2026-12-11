"""Flask user/admin account application with a persistent SQLite database."""

import os
import re
import secrets
from datetime import datetime, timezone
from functools import wraps
from pathlib import Path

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
from sqlalchemy.exc import IntegrityError

BASE_DIR = Path(__file__).resolve().parent
INSTANCE_DIR = BASE_DIR / "instance"
INSTANCE_DIR.mkdir(exist_ok=True)

USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,32}$")
MIN_PASSWORD_LEN = 8
MAX_PASSWORD_LEN = 128


def _env_flag(name, default=False):
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _load_secret_key():
    """Use SECRET_KEY from the environment, otherwise a key persisted on disk.

    Persisting the key means sessions survive restarts without hardcoding a
    secret in source control.
    """
    env_key = os.environ.get("SECRET_KEY")
    if env_key:
        return env_key
    key_file = INSTANCE_DIR / "secret_key"
    if key_file.exists():
        return key_file.read_text(encoding="utf-8").strip()
    key = secrets.token_hex(32)
    key_file.write_text(key, encoding="utf-8")
    try:
        os.chmod(key_file, 0o600)
    except OSError:
        pass
    return key


# --------------------------------------------------------------------------- #
# App & extensions
# --------------------------------------------------------------------------- #
app = Flask(__name__, instance_path=str(INSTANCE_DIR))

# Set USE_HTTPS=1 in production (behind TLS) to force HTTPS and secure cookies.
USE_HTTPS = _env_flag("USE_HTTPS", default=False)

app.config.update(
    SECRET_KEY=_load_secret_key(),
    SQLALCHEMY_DATABASE_URI=os.environ.get(
        "DATABASE_URL", f"sqlite:///{(INSTANCE_DIR / 'app.db').as_posix()}"
    ),
    SQLALCHEMY_TRACK_MODIFICATIONS=False,
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=USE_HTTPS,
    PERMANENT_SESSION_LIFETIME=60 * 60 * 8,  # 8 hours
    WTF_CSRF_TIME_LIMIT=None,  # token lives as long as the session
)

db = SQLAlchemy(app)
csrf = CSRFProtect(app)
limiter = Limiter(
    get_remote_address,
    app=app,
    default_limits=[],
    storage_uri=os.environ.get("RATELIMIT_STORAGE_URI", "memory://"),
)
Talisman(
    app,
    force_https=USE_HTTPS,
    strict_transport_security=USE_HTTPS,
    session_cookie_secure=USE_HTTPS,
    content_security_policy={
        "default-src": "'self'",
        "style-src": "'self'",
        "script-src": "'self'",
        "img-src": "'self' data:",
        "form-action": "'self'",
        "frame-ancestors": "'none'",
    },
)

ph = PasswordHasher()
# Used to equalise timing when a username does not exist.
_DUMMY_HASH = ph.hash(secrets.token_urlsafe(16))


# --------------------------------------------------------------------------- #
# Model
# --------------------------------------------------------------------------- #
class User(db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(32), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    is_admin = db.Column(db.Boolean, nullable=False, default=False)
    # Incremented on every password change so existing sessions are invalidated.
    session_version = db.Column(db.Integer, nullable=False, default=0)
    created_at = db.Column(
        db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc)
    )

    def set_password(self, password):
        self.password_hash = ph.hash(password)
        self.session_version = (self.session_version or 0) + 1

    def check_password(self, password):
        try:
            ph.verify(self.password_hash, password)
        except (VerifyMismatchError, VerificationError, InvalidHashError):
            return False
        if ph.check_needs_rehash(self.password_hash):
            self.password_hash = ph.hash(password)
            db.session.commit()
        return True


with app.app_context():
    db.create_all()


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def validate_username(username):
    if not USERNAME_RE.fullmatch(username or ""):
        return (
            "Username must be 3-32 characters and contain only letters, "
            "digits, '.', '_' or '-'."
        )
    return None


def validate_password(password):
    if not password or len(password) < MIN_PASSWORD_LEN:
        return f"Password must be at least {MIN_PASSWORD_LEN} characters."
    if len(password) > MAX_PASSWORD_LEN:
        return f"Password must be at most {MAX_PASSWORD_LEN} characters."
    return None


def authenticate(username, password):
    """Return the matching User or None, with roughly constant timing."""
    user = db.session.execute(
        db.select(User).filter_by(username=username)
    ).scalar_one_or_none()
    if user is None:
        try:
            ph.verify(_DUMMY_HASH, password or "")
        except VerificationError:
            pass
        return None
    return user if user.check_password(password or "") else None


def login_session(user):
    session.clear()  # prevent session fixation
    session.permanent = True
    session["user_id"] = user.id
    session["session_version"] = user.session_version


@app.before_request
def load_current_user():
    g.user = None
    user_id = session.get("user_id")
    if user_id is None:
        return
    user = db.session.get(User, user_id)
    if user is None or user.session_version != session.get("session_version"):
        session.clear()
        return
    g.user = user


@app.context_processor
def inject_user():
    return {"current_user": g.get("user")}


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.user is None:
            flash("Please log in first.", "error")
            return redirect(url_for("login"))
        return view(*args, **kwargs)

    return wrapped


def admin_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.user is None:
            flash("Please log in as an administrator.", "error")
            return redirect(url_for("admin_login"))
        if not g.user.is_admin:
            abort(403)
        return view(*args, **kwargs)

    return wrapped


# --------------------------------------------------------------------------- #
# Routes
# --------------------------------------------------------------------------- #
@app.route("/")
def index():
    return render_template("index.html")


@app.route("/create_user", methods=["GET", "POST"])
@limiter.limit("10 per hour", methods=["POST"])
def create_user():
    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""
        confirm = request.form.get("confirm_password") or ""

        error = validate_username(username) or validate_password(password)
        if not error and password != confirm:
            error = "Passwords do not match."
        if error:
            return render_template("create_user.html", error=error, username=username), 400

        user = User(username=username, is_admin=False)
        user.set_password(password)
        db.session.add(user)
        try:
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            return (
                render_template(
                    "create_user.html",
                    error="That username is already taken.",
                    username=username,
                ),
                409,
            )
        flash("Account created. You can now log in.", "success")
        return redirect(url_for("login"))
    return render_template("create_user.html")


@app.route("/login", methods=["GET", "POST"])
@limiter.limit("10 per minute", methods=["POST"])
def login():
    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""
        user = authenticate(username, password)
        if user is None:
            return (
                render_template(
                    "login.html", error="Wrong username or password", username=username
                ),
                401,
            )
        login_session(user)
        return redirect(url_for("user"))
    if g.user is not None:
        return redirect(url_for("user"))
    return render_template("login.html")


@app.route("/admin_login", methods=["GET", "POST"])
@limiter.limit("5 per minute", methods=["POST"])
def admin_login():
    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""
        user = authenticate(username, password)
        if user is None or not user.is_admin:
            return (
                render_template(
                    "admin_login.html",
                    error="Wrong username or password",
                    username=username,
                ),
                401,
            )
        login_session(user)
        return redirect(url_for("admin"))
    if g.user is not None and g.user.is_admin:
        return redirect(url_for("admin"))
    return render_template("admin_login.html")


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("index"))


@app.route("/user", methods=["GET"])
@login_required
def user():
    return render_template("user.html", username=g.user.username)


@app.route("/admin", methods=["GET"])
@admin_required
def admin():
    return render_template("admin.html", username=g.user.username)


@app.route("/admin/reset_password", methods=["GET", "POST"])
@admin_required
def reset_password():
    users = db.session.execute(
        db.select(User).filter_by(is_admin=False).order_by(User.username)
    ).scalars().all()

    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""
        confirm = request.form.get("confirm_password") or ""

        target = db.session.execute(
            db.select(User).filter_by(username=username)
        ).scalar_one_or_none()

        error = None
        if target is None:
            error = "No such user."
        elif target.is_admin:
            error = "Administrator passwords cannot be reset from this panel."
        else:
            error = validate_password(password)
            if not error and password != confirm:
                error = "Passwords do not match."

        if error:
            return (
                render_template(
                    "admin_reset.html", users=users, error=error, selected=username
                ),
                400,
            )

        target.set_password(password)  # also invalidates the user's sessions
        db.session.commit()
        app.logger.info(
            "Admin %r reset password for user %r", g.user.username, target.username
        )
        flash(f"Password for '{target.username}' has been reset.", "success")
        return redirect(url_for("reset_password"))

    return render_template("admin_reset.html", users=users)


# --------------------------------------------------------------------------- #
# Error handlers
# --------------------------------------------------------------------------- #
@app.errorhandler(CSRFError)
def handle_csrf_error(e):
    return render_template("error.html", code=400, message="Your form expired or was invalid. Please try again."), 400


@app.errorhandler(403)
def forbidden(e):
    return render_template("error.html", code=403, message="You do not have access to this page."), 403


@app.errorhandler(404)
def not_found(e):
    return render_template("error.html", code=404, message="Page not found."), 404


@app.errorhandler(429)
def too_many_requests(e):
    return render_template("error.html", code=429, message="Too many attempts. Please wait and try again."), 429


# --------------------------------------------------------------------------- #
# CLI: create administrator accounts
# --------------------------------------------------------------------------- #
@app.cli.command("create-admin")
@click.argument("username")
@click.password_option()
def create_admin_command(username, password):
    """Create an admin account, or promote/reset an existing one."""
    error = validate_username(username) or validate_password(password)
    if error:
        raise click.ClickException(error)
    user = db.session.execute(
        db.select(User).filter_by(username=username)
    ).scalar_one_or_none()
    if user is None:
        user = User(username=username, is_admin=True)
        db.session.add(user)
        action = "Created"
    else:
        user.is_admin = True
        action = "Updated"
    user.set_password(password)
    db.session.commit()
    click.echo(f"{action} admin account '{username}'.")


def bootstrap_admin_from_env():
    """Create the first admin from ADMIN_USERNAME / ADMIN_PASSWORD if none exists."""
    username = os.environ.get("ADMIN_USERNAME")
    password = os.environ.get("ADMIN_PASSWORD")
    if not (username and password):
        return
    with app.app_context():
        exists = db.session.execute(
            db.select(User).filter_by(is_admin=True)
        ).first()
        if exists:
            return
        error = validate_username(username) or validate_password(password)
        if error:
            raise SystemExit(f"Invalid ADMIN_USERNAME/ADMIN_PASSWORD: {error}")
        if db.session.execute(db.select(User).filter_by(username=username)).first():
            raise SystemExit(f"Cannot bootstrap admin: username '{username}' is taken.")
        admin_user = User(username=username, is_admin=True)
        admin_user.set_password(password)
        db.session.add(admin_user)
        db.session.commit()
        app.logger.warning("Bootstrapped admin account '%s'.", username)


bootstrap_admin_from_env()


if __name__ == "__main__":
    app.run(debug=_env_flag("FLASK_DEBUG"))
