from __future__ import annotations

import os
import re
import secrets
from datetime import datetime, timezone
from functools import wraps

from flask import (
    Flask,
    abort,
    flash,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from flask_login import (
    LoginManager,
    UserMixin,
    current_user,
    login_required,
    login_user,
    logout_user,
)
from flask_sqlalchemy import SQLAlchemy
from flask_wtf.csrf import CSRFProtect
from sqlalchemy import func
from werkzeug.security import check_password_hash, generate_password_hash

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,80}$")
MIN_PASSWORD_LENGTH = 6

db = SQLAlchemy()
login_manager = LoginManager()
csrf = CSRFProtect()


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

    def set_password(self, password: str) -> None:
        self.password_hash = generate_password_hash(password)

    def check_password(self, password: str) -> bool:
        return check_password_hash(self.password_hash, password)

    @property
    def is_admin(self) -> bool:
        return self.role == "admin"


@login_manager.user_loader
def load_user(user_id: str) -> User | None:
    try:
        uid = int(user_id)
    except (TypeError, ValueError):
        return None
    return db.session.get(User, uid)


def _get_or_create_secret_key() -> str:
    env_key = os.environ.get("SECRET_KEY")
    if env_key:
        return env_key

    key_path = os.path.join(BASE_DIR, ".secret_key")
    if os.path.exists(key_path):
        with open(key_path, "r", encoding="utf-8") as fh:
            stored = fh.read().strip()
            if stored:
                return stored

    generated = secrets.token_hex(32)
    with open(key_path, "w", encoding="utf-8") as fh:
        fh.write(generated)
    return generated


def admin_required(view_func):
    @wraps(view_func)
    def wrapped(*args, **kwargs):
        if not current_user.is_authenticated:
            flash("Please log in as an administrator to access that page.", "error")
            return redirect(url_for("admin_login"))
        if not current_user.is_admin:
            abort(403)
        return view_func(*args, **kwargs)

    return wrapped


def _seed_default_admin() -> None:
    existing_admin = User.query.filter_by(role="admin").first()
    if existing_admin is not None:
        return

    admin_username = os.environ.get("ADMIN_USERNAME", "admin").strip() or "admin"
    admin_password = os.environ.get("ADMIN_PASSWORD", "Admin123!")

    # Avoid colliding with an existing non-admin user of the same name.
    existing_user = User.query.filter(
        func.lower(User.username) == admin_username.lower()
    ).first()
    if existing_user is not None:
        return

    admin_user = User(username=admin_username, role="admin")
    admin_user.set_password(admin_password)
    db.session.add(admin_user)
    db.session.commit()


def create_app(test_config: dict | None = None) -> Flask:
    app = Flask(__name__)

    default_db_path = os.path.join(BASE_DIR, "app.db")
    app.config.from_mapping(
        SECRET_KEY=_get_or_create_secret_key(),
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

    with app.app_context():
        db.create_all()
        _seed_default_admin()

    @app.after_request
    def add_security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault(
            "Referrer-Policy", "strict-origin-when-cross-origin"
        )
        return response

    @app.errorhandler(403)
    def forbidden(_error):
        return (
            render_template(
                "error.html",
                code=403,
                title="Access Denied",
                message="You do not have permission to view this page.",
            ),
            403,
        )

    @app.errorhandler(404)
    def not_found(_error):
        return (
            render_template(
                "error.html",
                code=404,
                title="Page Not Found",
                message="The page you requested could not be found.",
            ),
            404,
        )

    @app.route("/")
    def index():
        return render_template("index.html")

    @app.route("/create_user", methods=["GET", "POST"])
    def create_user():
        if request.method == "POST":
            username = (request.form.get("username") or "").strip()
            password = request.form.get("password") or ""

            if not USERNAME_RE.match(username):
                return (
                    render_template(
                        "create_user.html",
                        error=(
                            "Username must be 3-80 characters and contain only "
                            "letters, numbers, underscores, hyphens, or periods."
                        ),
                        username=username,
                    ),
                    400,
                )

            if len(password) < MIN_PASSWORD_LENGTH or not password.strip():
                return (
                    render_template(
                        "create_user.html",
                        error=(
                            f"Password must be at least {MIN_PASSWORD_LENGTH} "
                            "characters long."
                        ),
                        username=username,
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

            flash(
                f"Account '{username}' created successfully! You can now log in.",
                "success",
            )
            return redirect(url_for("login"))

        return render_template("create_user.html")

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if current_user.is_authenticated:
            if current_user.is_admin:
                return redirect(url_for("admin"))
            return redirect(url_for("user"))

        if request.method == "POST":
            username = (request.form.get("username") or "").strip()
            password = request.form.get("password") or ""

            account = User.query.filter(
                func.lower(User.username) == username.lower(),
                User.role == "user",
            ).first()

            if account is not None and account.check_password(password):
                login_user(account)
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
                func.lower(User.username) == username.lower(),
                User.role == "admin",
            ).first()

            if account is not None and account.check_password(password):
                login_user(account)
                return redirect(url_for("admin"))

            return (
                render_template(
                    "admin_login.html",
                    error="Wrong admin username or password.",
                    username=username,
                ),
                401,
            )

        return render_template("admin_login.html")

    @app.route("/user", methods=["GET"])
    @login_required
    def user():
        if current_user.is_admin:
            return redirect(url_for("admin"))
        return render_template("user.html", username=current_user.username)

    @app.route("/admin", methods=["GET"])
    @admin_required
    def admin():
        users = (
            User.query.filter_by(role="user")
            .order_by(func.lower(User.username))
            .all()
        )
        return render_template(
            "admin.html", username=current_user.username, users=users
        )

    @app.route("/admin/reset_password", methods=["GET", "POST"])
    @admin_required
    def reset_password():
        users = (
            User.query.filter_by(role="user")
            .order_by(func.lower(User.username))
            .all()
        )

        if request.method == "POST":
            username = (request.form.get("username") or "").strip()
            new_password = request.form.get("password") or ""

            if not username:
                return (
                    render_template(
                        "admin_reset.html",
                        users=users,
                        error="Please enter a username.",
                    ),
                    400,
                )

            if len(new_password) < MIN_PASSWORD_LENGTH or not new_password.strip():
                return (
                    render_template(
                        "admin_reset.html",
                        users=users,
                        selected_username=username,
                        error=(
                            f"New password must be at least {MIN_PASSWORD_LENGTH} "
                            "characters long."
                        ),
                    ),
                    400,
                )

            target_user = User.query.filter(
                func.lower(User.username) == username.lower(),
                User.role == "user",
            ).first()

            if target_user is None:
                return (
                    render_template(
                        "admin_reset.html",
                        users=users,
                        selected_username=username,
                        error=f"User '{username}' was not found.",
                    ),
                    404,
                )

            target_user.set_password(new_password)
            db.session.commit()

            return render_template(
                "admin_reset.html",
                users=users,
                success=f"Password for user '{target_user.username}' has been reset.",
            )

        selected_username = (request.args.get("username") or "").strip()
        return render_template(
            "admin_reset.html",
            users=users,
            selected_username=selected_username,
        )

    @app.route("/logout", methods=["POST"])
    @login_required
    def logout():
        logout_user()
        session.clear()
        flash("You have been logged out.", "success")
        return redirect(url_for("index"))

    return app


app = create_app()


if __name__ == "__main__":
    debug_mode = os.environ.get("FLASK_DEBUG", "false").lower() == "true"
    app.run(host="127.0.0.1", port=int(os.environ.get("PORT", "5000")), debug=debug_mode)
