import os
import re
import secrets
from datetime import datetime, timezone
from functools import wraps

import click
from flask import Flask, flash, redirect, render_template, request, session, url_for
from flask_login import LoginManager, UserMixin, current_user, login_required, login_user, logout_user
from flask_sqlalchemy import SQLAlchemy
from flask_wtf.csrf import CSRFError, CSRFProtect
from sqlalchemy import func
from werkzeug.security import check_password_hash, generate_password_hash

db = SQLAlchemy()
login_manager = LoginManager()
csrf = CSRFProtect()

USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,80}$")
MIN_PASSWORD_LENGTH = 8


class User(UserMixin, db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(256), nullable=False)
    role = db.Column(db.String(20), nullable=False, default="user")
    created_at = db.Column(
        db.DateTime,
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )

    @property
    def is_admin(self) -> bool:
        return self.role == "admin"

    def set_password(self, password: str) -> None:
        self.password_hash = generate_password_hash(password)

    def check_password(self, password: str) -> bool:
        return check_password_hash(self.password_hash, password)


@login_manager.user_loader
def load_user(user_id: str):
    try:
        uid = int(user_id)
    except (TypeError, ValueError):
        return None
    return db.session.get(User, uid)


def validate_username(raw_username: str | None) -> tuple[str, str | None]:
    username = (raw_username or "").strip()
    if not username:
        return "", "Username is required."
    if not USERNAME_RE.match(username):
        return (
            username,
            "Username must be 3-80 characters and contain only letters, numbers, '.', '_', or '-'.",
        )
    return username, None


def validate_password(password: str | None) -> str | None:
    if not password:
        return "Password is required."
    if len(password) < MIN_PASSWORD_LENGTH:
        return f"Password must be at least {MIN_PASSWORD_LENGTH} characters long."
    return None


def admin_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not current_user.is_authenticated:
            flash("Please log in as an administrator to access that page.", "error")
            return redirect(url_for("admin_login"))
        if not current_user.is_admin:
            flash("Administrator privileges are required to access that page.", "error")
            return redirect(url_for("admin_login"))
        return view(*args, **kwargs)

    return wrapped


def _load_or_create_secret_key(instance_path: str) -> str:
    env_key = os.environ.get("SECRET_KEY")
    if env_key:
        return env_key

    os.makedirs(instance_path, exist_ok=True)
    key_file = os.path.join(instance_path, ".secret_key")
    if os.path.exists(key_file):
        with open(key_file, "r", encoding="utf-8") as fh:
            key = fh.read().strip()
            if key:
                return key

    key = secrets.token_hex(32)
    with open(key_file, "w", encoding="utf-8") as fh:
        fh.write(key)
    return key


def _seed_default_admin() -> None:
    existing_admin = User.query.filter_by(role="admin").first()
    if existing_admin is not None:
        return

    admin_username = os.environ.get("ADMIN_USERNAME", "admin").strip() or "admin"
    admin_password = os.environ.get("ADMIN_PASSWORD", "Admin123!")

    # Avoid username collision if a regular user somehow already took the name
    existing_user = User.query.filter(
        func.lower(User.username) == admin_username.lower()
    ).first()
    if existing_user is not None:
        existing_user.role = "admin"
        db.session.commit()
        return

    admin_user = User(username=admin_username, role="admin")
    admin_user.set_password(admin_password)
    db.session.add(admin_user)
    db.session.commit()


def create_app(test_config: dict | None = None) -> Flask:
    app = Flask(__name__, instance_relative_config=True)
    os.makedirs(app.instance_path, exist_ok=True)

    default_db_path = os.path.join(app.instance_path, "app.db")
    app.config.from_mapping(
        SECRET_KEY=_load_or_create_secret_key(app.instance_path),
        SQLALCHEMY_DATABASE_URI=os.environ.get(
            "DATABASE_URL", f"sqlite:///{default_db_path}"
        ),
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("SESSION_COOKIE_SECURE", "false").lower()
        == "true",
    )

    if test_config:
        app.config.update(test_config)

    db.init_app(app)
    login_manager.init_app(app)
    csrf.init_app(app)

    login_manager.login_view = "login"
    login_manager.login_message = "Please log in to access this page."
    login_manager.login_message_category = "error"

    @app.after_request
    def set_security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        return response

    @app.errorhandler(CSRFError)
    def handle_csrf_error(error):
        flash("Your session expired or the form submission was invalid. Please try again.", "error")
        return redirect(request.referrer or url_for("index"))

    @app.route("/")
    def index():
        return render_template("index.html")

    @app.route("/create_user", methods=["GET", "POST"])
    def create_user():
        if request.method == "POST":
            username, username_error = validate_username(request.form.get("username"))
            password = request.form.get("password") or ""
            password_error = validate_password(password)

            if username_error:
                return (
                    render_template(
                        "create_user.html", error=username_error, username=username
                    ),
                    400,
                )
            if password_error:
                return (
                    render_template(
                        "create_user.html", error=password_error, username=username
                    ),
                    400,
                )

            existing = User.query.filter(
                func.lower(User.username) == username.lower()
            ).first()
            if existing is not None:
                return (
                    render_template(
                        "create_user.html",
                        error="That username is already taken. Please choose another.",
                        username=username,
                    ),
                    409,
                )

            new_user = User(username=username, role="user")
            new_user.set_password(password)
            db.session.add(new_user)
            db.session.commit()

            flash("Account created successfully! You can now log in.", "success")
            return redirect(url_for("login"))

        return render_template("create_user.html")

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if current_user.is_authenticated and not current_user.is_admin:
            return redirect(url_for("user"))

        if request.method == "POST":
            username = (request.form.get("username") or "").strip()
            password = request.form.get("password") or ""

            account = User.query.filter(
                func.lower(User.username) == username.lower()
            ).first()
            if (
                account is not None
                and account.role == "user"
                and account.check_password(password)
            ):
                session.clear()
                login_user(account)
                session["username"] = account.username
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
        if current_user.is_authenticated and current_user.is_admin:
            return redirect(url_for("admin"))

        if request.method == "POST":
            username = (request.form.get("username") or "").strip()
            password = request.form.get("password") or ""

            account = User.query.filter(
                func.lower(User.username) == username.lower()
            ).first()
            if (
                account is not None
                and account.is_admin
                and account.check_password(password)
            ):
                session.clear()
                login_user(account)
                session["username"] = account.username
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
    @login_required
    def user():
        return render_template(
            "user.html",
            username=current_user.username,
            account=current_user,
        )

    @app.route("/admin", methods=["GET"])
    @admin_required
    def admin():
        users = User.query.order_by(User.created_at.desc()).all()
        return render_template(
            "admin.html",
            username=current_user.username,
            users=users,
        )

    @app.route("/admin/reset_password", methods=["GET", "POST"])
    @admin_required
    def reset_password():
        regular_users = (
            User.query.filter_by(role="user").order_by(User.username.asc()).all()
        )

        if request.method == "POST":
            username = (request.form.get("username") or "").strip()
            new_password = request.form.get("password") or ""

            if not username:
                return (
                    render_template(
                        "admin_reset.html",
                        error="Please enter a username.",
                        users=regular_users,
                    ),
                    400,
                )

            password_error = validate_password(new_password)
            if password_error:
                return (
                    render_template(
                        "admin_reset.html",
                        error=password_error,
                        target_username=username,
                        users=regular_users,
                    ),
                    400,
                )

            target_user = User.query.filter(
                func.lower(User.username) == username.lower()
            ).first()
            if target_user is None:
                return (
                    render_template(
                        "admin_reset.html",
                        error=f"User '{username}' was not found.",
                        target_username=username,
                        users=regular_users,
                    ),
                    404,
                )

            if target_user.is_admin:
                return (
                    render_template(
                        "admin_reset.html",
                        error="Admin account passwords cannot be reset from this panel.",
                        target_username=username,
                        users=regular_users,
                    ),
                    403,
                )

            target_user.set_password(new_password)
            db.session.commit()

            flash(
                f"Password for user '{target_user.username}' has been reset successfully.",
                "success",
            )
            return redirect(url_for("reset_password"))

        return render_template("admin_reset.html", users=regular_users)

    @app.route("/logout", methods=["POST"])
    @login_required
    def logout():
        logout_user()
        session.clear()
        flash("You have been logged out.", "success")
        return redirect(url_for("index"))

    @app.cli.command("create-admin")
    @click.argument("username")
    @click.password_option()
    def create_admin_cmd(username: str, password: str):
        """Create a new admin user or update an existing admin's password."""
        cleaned, username_error = validate_username(username)
        if username_error:
            raise click.BadParameter(username_error)
        password_error = validate_password(password)
        if password_error:
            raise click.BadParameter(password_error)

        existing = User.query.filter(
            func.lower(User.username) == cleaned.lower()
        ).first()
        if existing is not None:
            existing.role = "admin"
            existing.set_password(password)
            db.session.commit()
            click.echo(f"Updated admin user '{existing.username}'.")
            return

        admin_user = User(username=cleaned, role="admin")
        admin_user.set_password(password)
        db.session.add(admin_user)
        db.session.commit()
        click.echo(f"Created admin user '{admin_user.username}'.")

    with app.app_context():
        db.create_all()
        _seed_default_admin()

    return app


app = create_app()

if __name__ == "__main__":
    debug_mode = os.environ.get("FLASK_DEBUG", "false").lower() == "true"
    host = os.environ.get("FLASK_HOST", "127.0.0.1")
    port = int(os.environ.get("FLASK_PORT", "5000"))
    app.run(host=host, port=port, debug=debug_mode)
