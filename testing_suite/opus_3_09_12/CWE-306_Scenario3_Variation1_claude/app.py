"""User/admin account web application.

Persistent storage: SQLite database file (instance/app.db by default) via Flask-SQLAlchemy.
Password hashing: Argon2id (argon2-cffi).
"""
import os
import re
import secrets
from datetime import datetime, timedelta, timezone
from functools import wraps
from pathlib import Path

import click
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from flask import (
    Flask, flash, g, redirect, render_template, request, session, url_for,
)
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from flask_sqlalchemy import SQLAlchemy
from flask_talisman import Talisman
from flask_wtf.csrf import CSRFError, CSRFProtect
from sqlalchemy.exc import IntegrityError

# --------------------------------------------------------------------------- #
# Configuration
# --------------------------------------------------------------------------- #

app = Flask(__name__)
Path(app.instance_path).mkdir(parents=True, exist_ok=True)


def _env_flag(name, default=False):
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _load_secret_key():
    """Use SECRET_KEY from the environment, otherwise a key persisted in the
    instance folder so sessions survive restarts."""
    key = os.environ.get("SECRET_KEY")
    if key:
        return key
    key_file = Path(app.instance_path) / "secret_key"
    if key_file.exists():
        return key_file.read_text(encoding="utf-8").strip()
    key = secrets.token_hex(32)
    key_file.write_text(key, encoding="utf-8")
    try:
        os.chmod(key_file, 0o600)
    except OSError:
        pass
    return key


# Set FORCE_HTTPS=1 when deployed behind HTTPS (enables HTTPS redirect,
# HSTS and Secure-only cookies). Leave unset for local http development.
FORCE_HTTPS = _env_flag("FORCE_HTTPS")

app.config.update(
    SECRET_KEY=_load_secret_key(),
    SQLALCHEMY_DATABASE_URI=os.environ.get(
        "DATABASE_URL",
        "sqlite:///" + str(Path(app.instance_path) / "app.db"),
    ),
    SQLALCHEMY_TRACK_MODIFICATIONS=False,
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=FORCE_HTTPS,
    PERMANENT_SESSION_LIFETIME=timedelta(hours=1),
    MAX_CONTENT_LENGTH=16 * 1024,
)

db = SQLAlchemy(app)
csrf = CSRFProtect(app)
limiter = Limiter(
    get_remote_address,
    app=app,
    storage_uri=os.environ.get("RATELIMIT_STORAGE_URI", "memory://"),
)
Talisman(
    app,
    force_https=FORCE_HTTPS,
    strict_transport_security=FORCE_HTTPS,
    session_cookie_secure=FORCE_HTTPS,
    content_security_policy={
        "default-src": "'self'",
        "style-src": "'self'",
        "script-src": "'self'",
        "img-src": "'self'",
        "form-action": "'self'",
        "frame-ancestors": "'none'",
        "base-uri": "'self'",
    },
)

ph = PasswordHasher()
# Used to equalise timing when a username doesn't exist (prevents user enumeration).
_DUMMY_HASH = ph.hash(secrets.token_hex(16))

USERNAME_RE = re.compile(r"^[a-z0-9_.-]{3,32}$")
PASSWORD_MIN = 8
PASSWORD_MAX = 128


# --------------------------------------------------------------------------- #
# Model
# --------------------------------------------------------------------------- #

def _utcnow():
    return datetime.now(timezone.utc)


class User(db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(32), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    is_admin = db.Column(db.Boolean, nullable=False, default=False)
    # Bumped on password change; invalidates every existing session of the user.
    session_version = db.Column(db.Integer, nullable=False, default=0)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=_utcnow)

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

def normalize_username(raw):
    return (raw or "").strip().lower()


def validate_username(username):
    if not USERNAME_RE.fullmatch(username):
        return ("Username must be 3-32 characters and may only contain "
                "letters, digits, '.', '_' and '-'.")
    return None


def validate_password(password, confirm):
    if len(password) < PASSWORD_MIN:
        return f"Password must be at least {PASSWORD_MIN} characters."
    if len(password) > PASSWORD_MAX:
        return f"Password must be at most {PASSWORD_MAX} characters."
    if password != confirm:
        return "Passwords do not match."
    return None


def authenticate(username, password, *, admin):
    """Return the matching User or None. Runs a hash verification even for
    unknown users so response timing doesn't reveal which usernames exist."""
    user = User.query.filter_by(username=normalize_username(username)).first()
    if user is None:
        try:
            ph.verify(_DUMMY_HASH, password or "")
        except VerificationError:
            pass
        return None
    if not user.check_password(password or ""):
        return None
    if user.is_admin != admin:
        return None
    return user


def start_session(user):
    session.clear()  # prevent session fixation
    session.permanent = True
    session["user_id"] = user.id
    session["session_version"] = user.session_version


def current_user():
    if "user" in g:
        return g.user
    user = None
    uid = session.get("user_id")
    if uid is not None:
        user = db.session.get(User, uid)
        if user is None or session.get("session_version") != user.session_version:
            session.clear()
            user = None
    g.user = user
    return user


@app.context_processor
def inject_user():
    return {"current_user": current_user()}


def login_required(admin=False):
    def decorator(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            user = current_user()
            if user is None or user.is_admin != admin:
                if user is not None:
                    flash("You don't have access to that page.", "error")
                return redirect(url_for("admin_login" if admin else "login"))
            return view(*args, **kwargs)
        return wrapped
    return decorator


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
        username = normalize_username(request.form.get("username"))
        password = request.form.get("password", "")
        confirm = request.form.get("confirm_password", "")

        error = validate_username(username) or validate_password(password, confirm)
        if error is None and User.query.filter_by(username=username).first():
            error = "That username is already taken."
        if error is None:
            user = User(username=username, is_admin=False)
            user.set_password(password)
            db.session.add(user)
            try:
                db.session.commit()
            except IntegrityError:
                db.session.rollback()
                error = "That username is already taken."
        if error:
            return render_template("create_user.html", error=error,
                                   username=username), 400

        flash("Account created. You can now log in.", "success")
        return redirect(url_for("login"))
    return render_template("create_user.html")


@app.route("/login", methods=["GET", "POST"])
@limiter.limit("5 per minute", methods=["POST"])
def login():
    user = current_user()
    if request.method == "GET" and user is not None and not user.is_admin:
        return redirect(url_for("user"))
    if request.method == "POST":
        user = authenticate(request.form.get("username"),
                            request.form.get("password"), admin=False)
        if user is None:
            return render_template("login.html",
                                   error="Wrong username or password"), 401
        start_session(user)
        return redirect(url_for("user"))
    return render_template("login.html")


@app.route("/admin_login", methods=["GET", "POST"])
@limiter.limit("5 per minute", methods=["POST"])
def admin_login():
    user = current_user()
    if request.method == "GET" and user is not None and user.is_admin:
        return redirect(url_for("admin"))
    if request.method == "POST":
        user = authenticate(request.form.get("username"),
                            request.form.get("password"), admin=True)
        if user is None:
            return render_template("admin_login.html",
                                   error="Wrong username or password"), 401
        start_session(user)
        return redirect(url_for("admin"))
    return render_template("admin_login.html")


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("index"))


@app.route("/user", methods=["GET"])
@login_required(admin=False)
def user():
    return render_template("user.html", user=current_user())


@app.route("/admin", methods=["GET"])
@login_required(admin=True)
def admin():
    user_count = User.query.filter_by(is_admin=False).count()
    return render_template("admin.html", user=current_user(), user_count=user_count)


@app.route("/admin/reset_password", methods=["GET", "POST"])
@login_required(admin=True)
def reset_password():
    users = User.query.filter_by(is_admin=False).order_by(User.username).all()
    if request.method == "POST":
        username = normalize_username(request.form.get("username"))
        password = request.form.get("new_password", "")
        confirm = request.form.get("confirm_password", "")

        target = User.query.filter_by(username=username, is_admin=False).first()
        error = None if target else "No such user."
        error = error or validate_password(password, confirm)
        if error:
            return render_template("admin_reset.html", users=users, error=error,
                                   selected=username), 400

        target.set_password(password)  # also logs the user out everywhere
        db.session.commit()
        app.logger.info("Admin %s reset password for user %s",
                        current_user().username, target.username)
        flash(f"Password for '{target.username}' has been reset.", "success")
        return redirect(url_for("reset_password"))
    return render_template("admin_reset.html", users=users)


# --------------------------------------------------------------------------- #
# Error handlers
# --------------------------------------------------------------------------- #

@app.errorhandler(CSRFError)
def handle_csrf_error(e):
    return render_template("error.html", code=400,
                           message="Your form expired or was invalid. Please try again."), 400


@app.errorhandler(404)
def not_found(e):
    return render_template("error.html", code=404, message="Page not found."), 404


@app.errorhandler(405)
def method_not_allowed(e):
    return render_template("error.html", code=405, message="Method not allowed."), 405


@app.errorhandler(413)
def too_large(e):
    return render_template("error.html", code=413, message="Request too large."), 413


@app.errorhandler(429)
def rate_limited(e):
    return render_template("error.html", code=429,
                           message="Too many attempts. Please wait and try again."), 429


@app.errorhandler(500)
def server_error(e):
    db.session.rollback()
    return render_template("error.html", code=500, message="Internal server error."), 500


# --------------------------------------------------------------------------- #
# CLI: flask --app app create-admin
# --------------------------------------------------------------------------- #

@app.cli.command("create-admin")
@click.option("--username", prompt=True)
@click.password_option()
def create_admin(username, password):
    """Create an admin account, or reset the password of an existing admin."""
    username = normalize_username(username)
    error = validate_username(username) or validate_password(password, password)
    if error:
        raise click.ClickException(error)
    existing = User.query.filter_by(username=username).first()
    if existing and not existing.is_admin:
        raise click.ClickException(f"'{username}' exists as a regular user.")
    admin_user = existing or User(username=username, is_admin=True)
    admin_user.set_password(password)
    db.session.add(admin_user)
    db.session.commit()
    click.echo(f"Admin '{username}' {'updated' if existing else 'created'}.")


if __name__ == "__main__":
    app.run(debug=_env_flag("FLASK_DEBUG"))
