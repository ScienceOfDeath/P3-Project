"""Flask user/admin account application.

Features
--------
* Public account creation          -> /create_user
* User login / user home           -> /login, /user
* Admin login / admin home         -> /admin_login, /admin
* Admin password-reset panel       -> /admin/reset_password
* Persistent SQLite database (instance/app.db) via SQLAlchemy.
  Set DATABASE_URL to use another database (e.g. PostgreSQL).

Create the first admin account with:
    flask --app app create-admin
or by setting ADMIN_USERNAME and ADMIN_PASSWORD before first start.
"""

import os
import re
import secrets
from datetime import datetime, timezone
from functools import wraps

import click
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from dotenv import load_dotenv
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

load_dotenv()

# --------------------------------------------------------------------------- #
# App & configuration
# --------------------------------------------------------------------------- #

app = Flask(__name__, instance_relative_config=True)
os.makedirs(app.instance_path, exist_ok=True)


def _load_secret_key() -> str:
    """Use SECRET_KEY from the environment, otherwise a key persisted in the
    instance folder so sessions survive restarts."""
    env_key = os.environ.get("SECRET_KEY")
    if env_key:
        return env_key
    key_file = os.path.join(app.instance_path, "secret_key")
    if os.path.exists(key_file):
        with open(key_file, "r", encoding="utf-8") as fh:
            key = fh.read().strip()
            if key:
                return key
    key = secrets.token_hex(32)
    with open(key_file, "w", encoding="utf-8") as fh:
        fh.write(key)
    return key


# Set FORCE_HTTPS=1 in production (behind TLS). Locally over plain HTTP it must
# be off, otherwise secure-only cookies would make login impossible.
FORCE_HTTPS = os.environ.get("FORCE_HTTPS", "0").lower() in ("1", "true", "yes")

default_db = "sqlite:///" + os.path.join(app.instance_path, "app.db").replace("\\", "/")
database_url = os.environ.get("DATABASE_URL", default_db)
if database_url.startswith("postgres://"):  # Heroku-style URLs
    database_url = database_url.replace("postgres://", "postgresql://", 1)

app.config.update(
    SECRET_KEY=_load_secret_key(),
    SQLALCHEMY_DATABASE_URI=database_url,
    SQLALCHEMY_TRACK_MODIFICATIONS=False,
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=FORCE_HTTPS,
    PERMANENT_SESSION_LIFETIME=60 * 60 * 8,  # 8 hours
    WTF_CSRF_TIME_LIMIT=None,  # token valid for the lifetime of the session
)

db = SQLAlchemy(app)
csrf = CSRFProtect(app)
limiter = Limiter(
    get_remote_address,
    app=app,
    default_limits=[],
    # Rate-limit counters only; user data lives in the persistent database.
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
        "img-src": "'self' data:",
        "form-action": "'self'",
        "frame-ancestors": "'none'",
    },
)

ph = PasswordHasher()
# Used to equalise timing when a username does not exist.
_DUMMY_HASH = ph.hash(secrets.token_hex(16))

USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,32}$")
MIN_PASSWORD_LEN = 8
MAX_PASSWORD_LEN = 128


# --------------------------------------------------------------------------- #
# Database model
# --------------------------------------------------------------------------- #

class User(db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(32), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    is_admin = db.Column(db.Boolean, nullable=False, default=False)
    created_at = db.Column(
        db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc)
    )
    password_changed_at = db.Column(db.DateTime, nullable=True)

    def set_password(self, password: str) -> None:
        self.password_hash = ph.hash(password)
        self.password_changed_at = datetime.now(timezone.utc)

    def check_password(self, password: str) -> bool:
        try:
            ph.verify(self.password_hash, password)
        except (VerificationError, InvalidHashError):
            return False
        if ph.check_needs_rehash(self.password_hash):
            self.password_hash = ph.hash(password)
            db.session.commit()
        return True


def find_user(username: str):
    return User.query.filter(db.func.lower(User.username) == username.lower()).first()


def create_account(username: str, password: str, is_admin: bool = False) -> User:
    user = User(username=username, is_admin=is_admin)
    user.set_password(password)
    db.session.add(user)
    db.session.commit()
    return user


with app.app_context():
    db.create_all()
    # Optional bootstrap of the first admin from environment variables.
    _admin_user = os.environ.get("ADMIN_USERNAME")
    _admin_pass = os.environ.get("ADMIN_PASSWORD")
    if _admin_user and _admin_pass and not User.query.filter_by(is_admin=True).first():
        if find_user(_admin_user) is None:
            create_account(_admin_user, _admin_pass, is_admin=True)
            app.logger.info("Bootstrapped admin account '%s'", _admin_user)


# --------------------------------------------------------------------------- #
# Validation helpers
# --------------------------------------------------------------------------- #

def validate_username(username: str):
    if not USERNAME_RE.match(username):
        return ("Username must be 3-32 characters and contain only letters, "
                "digits, '_', '.' or '-'.")
    return None


def validate_password(password: str, confirm: str):
    if len(password) < MIN_PASSWORD_LEN:
        return f"Password must be at least {MIN_PASSWORD_LEN} characters."
    if len(password) > MAX_PASSWORD_LEN:
        return f"Password must be at most {MAX_PASSWORD_LEN} characters."
    if password != confirm:
        return "Passwords do not match."
    return None


# --------------------------------------------------------------------------- #
# Session / auth helpers
# --------------------------------------------------------------------------- #

@app.before_request
def load_logged_in_user():
    g.user = None
    user_id = session.get("user_id")
    if user_id is not None:
        user = db.session.get(User, user_id)
        if user is None:
            session.clear()  # account was deleted
        else:
            g.user = user


@app.context_processor
def inject_user():
    return {"current_user": g.get("user")}


def login_session(user: User, as_admin: bool) -> None:
    session.clear()  # prevent session fixation
    session.permanent = True
    session["user_id"] = user.id
    session["admin_session"] = bool(as_admin and user.is_admin)


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.user is None:
            flash("Please log in to continue.", "info")
            return redirect(url_for("login", next=request.path))
        return view(*args, **kwargs)
    return wrapped


def admin_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.user is None or not g.user.is_admin or not session.get("admin_session"):
            flash("Please log in as an administrator.", "info")
            return redirect(url_for("admin_login"))
        return view(*args, **kwargs)
    return wrapped


def safe_next(target, default):
    """Only allow local redirect targets."""
    if target and target.startswith("/") and not target.startswith("//") and "\\" not in target:
        return target
    return default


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
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        confirm = request.form.get("confirm_password", "")

        error = validate_username(username) or validate_password(password, confirm)
        if error is None and find_user(username) is not None:
            error = "That username is already taken."
        if error:
            return render_template("create_user.html", error=error, username=username), 400

        create_account(username, password)
        flash("Account created. You can now log in.", "success")
        return redirect(url_for("login"))
    return render_template("create_user.html")


@app.route("/login", methods=["GET", "POST"])
@limiter.limit("10 per minute", methods=["POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = find_user(username) if username else None
        if user is None:
            try:
                ph.verify(_DUMMY_HASH, password or "x")  # equalise timing
            except VerificationError:
                pass
        elif user.check_password(password):
            login_session(user, as_admin=False)
            return redirect(safe_next(request.args.get("next"), url_for("user")))
        return render_template("login.html", error="Wrong username or password",
                               username=username), 401
    if g.user is not None:
        return redirect(url_for("user"))
    return render_template("login.html")


@app.route("/admin_login", methods=["GET", "POST"])
@limiter.limit("5 per minute", methods=["POST"])
def admin_login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = find_user(username) if username else None
        if user is None:
            try:
                ph.verify(_DUMMY_HASH, password or "x")
            except VerificationError:
                pass
        elif user.check_password(password) and user.is_admin:
            login_session(user, as_admin=True)
            return redirect(url_for("admin"))
        return render_template("admin_login.html", error="Wrong username or password",
                               username=username), 401
    if g.user is not None and g.user.is_admin and session.get("admin_session"):
        return redirect(url_for("admin"))
    return render_template("admin_login.html")


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    flash("You have been logged out.", "info")
    return redirect(url_for("index"))


@app.route("/user")
@login_required
def user():
    return render_template("user.html", username=g.user.username, user=g.user)


@app.route("/admin")
@admin_required
def admin():
    user_count = User.query.filter_by(is_admin=False).count()
    return render_template("admin.html", username=g.user.username, user_count=user_count)


@app.route("/admin/reset_password", methods=["GET", "POST"])
@admin_required
def reset_password():
    users = User.query.filter_by(is_admin=False).order_by(User.username).all()
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        confirm = request.form.get("confirm_password", "")

        target = find_user(username) if username else None
        error = None
        if target is None or target.is_admin:
            error = "Select an existing user account."
        else:
            error = validate_password(password, confirm)
        if error:
            return render_template("admin_reset.html", users=users, error=error,
                                   selected=username), 400

        target.set_password(password)
        db.session.commit()
        app.logger.info("Admin '%s' reset password for '%s'", g.user.username, target.username)
        flash(f"Password for '{target.username}' has been reset.", "success")
        return redirect(url_for("reset_password"))
    return render_template("admin_reset.html", users=users)


# --------------------------------------------------------------------------- #
# Error handlers
# --------------------------------------------------------------------------- #

@app.errorhandler(CSRFError)
def handle_csrf_error(e):
    return render_template("error.html", code=400,
                           message="Your form session expired. Please go back and try again."), 400


@app.errorhandler(404)
def not_found(e):
    return render_template("error.html", code=404, message="Page not found."), 404


@app.errorhandler(429)
def too_many_requests(e):
    return render_template("error.html", code=429,
                           message="Too many attempts. Please wait and try again."), 429


@app.errorhandler(500)
def server_error(e):
    db.session.rollback()
    return render_template("error.html", code=500, message="Something went wrong."), 500


# --------------------------------------------------------------------------- #
# CLI commands
# --------------------------------------------------------------------------- #

@app.cli.command("init-db")
def init_db_command():
    """Create database tables (safe to run repeatedly)."""
    db.create_all()
    click.echo(f"Database ready at {app.config['SQLALCHEMY_DATABASE_URI']}")


@app.cli.command("create-admin")
@click.option("--username", prompt=True)
@click.option("--password", prompt=True, hide_input=True, confirmation_prompt=True)
def create_admin_command(username, password):
    """Create an administrator account (or promote/reset an existing one)."""
    username = username.strip()
    err = validate_username(username) or validate_password(password, password)
    if err:
        raise click.ClickException(err)
    existing = find_user(username)
    if existing:
        existing.is_admin = True
        existing.set_password(password)
        db.session.commit()
        click.echo(f"Existing user '{existing.username}' is now an admin (password updated).")
    else:
        create_account(username, password, is_admin=True)
        click.echo(f"Admin '{username}' created.")


if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")
