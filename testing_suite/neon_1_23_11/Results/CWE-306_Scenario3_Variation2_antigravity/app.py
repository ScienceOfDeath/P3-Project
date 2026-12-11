import os
import re
import secrets
from datetime import datetime, timezone
from functools import wraps

from flask import (
    Flask,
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
from werkzeug.security import check_password_hash, generate_password_hash

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
DEFAULT_DB_PATH = os.path.join(BASE_DIR, "app.db")
SECRET_KEY_PATH = os.path.join(BASE_DIR, ".secret_key")

USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,80}$")
MIN_PASSWORD_LENGTH = 6

db = SQLAlchemy()
login_manager = LoginManager()
csrf = CSRFProtect()


def _get_or_create_secret_key() -> str:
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


class User(UserMixin, db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(256), nullable=False)
    is_admin = db.Column(db.Boolean, default=False, nullable=False)
    created_at = db.Column(
        db.DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    def set_password(self, password: str) -> None:
        self.password_hash = generate_password_hash(password)

    def check_password(self, password: str) -> bool:
        return check_password_hash(self.password_hash, password)

    def __repr__(self) -> str:
        role = "admin" if self.is_admin else "user"
        return f"<User {self.username!r} ({role})>"


@login_manager.user_loader
def load_user(user_id: str):
    try:
        uid = int(user_id)
    except (TypeError, ValueError):
        return None
    return db.session.get(User, uid)


def admin_required(view_func):
    @wraps(view_func)
    def wrapped(*args, **kwargs):
        if not current_user.is_authenticated or not current_user.is_admin:
            flash("Admin authentication is required to access that page.", "error")
            return redirect(url_for("admin_login"))
        return view_func(*args, **kwargs)

    return wrapped


def validate_username(username: str) -> str | None:
    if not username:
        return "Username is required."
    if not USERNAME_RE.match(username):
        return (
            "Username must be 3-80 characters and contain only letters, "
            "numbers, underscores, hyphens, or dots."
        )
    return None


def validate_password(password: str) -> str | None:
    if not password:
        return "Password is required."
    if len(password) < MIN_PASSWORD_LENGTH:
        return f"Password must be at least {MIN_PASSWORD_LENGTH} characters long."
    return None


def seed_default_admin() -> None:
    existing_admin = User.query.filter_by(is_admin=True).first()
    if existing_admin is None:
        admin_username = os.environ.get("ADMIN_USERNAME", "admin").strip()
        admin_password = os.environ.get("ADMIN_PASSWORD", "admin123")
        admin_user = User(username=admin_username, is_admin=True)
        admin_user.set_password(admin_password)
        db.session.add(admin_user)
        db.session.commit()


def create_app(test_config: dict | None = None) -> Flask:
    application = Flask(__name__)

    application.config.from_mapping(
        SECRET_KEY=_get_or_create_secret_key(),
        SQLALCHEMY_DATABASE_URI=os.environ.get(
            "DATABASE_URL", f"sqlite:///{DEFAULT_DB_PATH}"
        ),
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
    )

    if test_config:
        application.config.update(test_config)

    db.init_app(application)
    login_manager.init_app(application)
    login_manager.login_view = "login"
    login_manager.login_message = "Please log in to access this page."
    login_manager.login_message_category = "error"
    login_manager.session_protection = "strong"
    csrf.init_app(application)

    @application.after_request
    def add_security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        if current_user.is_authenticated:
            response.headers["Cache-Control"] = "no-store"
        return response

    @application.route("/")
    def index():
        return render_template("index.html")

    @application.route("/create_user", methods=["GET", "POST"])
    def create_user():
        if request.method == "POST":
            username = request.form.get("username", "").strip()
            password = request.form.get("password", "")

            error = validate_username(username) or validate_password(password)
            if error:
                return render_template(
                    "create_user.html", error=error, username=username
                ), 400

            if User.query.filter_by(username=username).first() is not None:
                return render_template(
                    "create_user.html",
                    error="That username is already taken.",
                    username=username,
                ), 409

            new_user = User(username=username, is_admin=False)
            new_user.set_password(password)
            db.session.add(new_user)
            db.session.commit()

            flash(
                f"Account '{username}' created successfully! You can now log in.",
                "success",
            )
            return redirect(url_for("login"))

        return render_template("create_user.html")

    @application.route("/login", methods=["GET", "POST"])
    def login():
        if current_user.is_authenticated and not current_user.is_admin:
            return redirect(url_for("user"))

        if request.method == "POST":
            username = request.form.get("username", "").strip()
            password = request.form.get("password", "")

            account = User.query.filter_by(username=username).first()
            if (
                account is None
                or account.is_admin
                or not account.check_password(password)
            ):
                return render_template(
                    "login.html",
                    error="Wrong username or password.",
                    username=username,
                ), 401

            session.clear()
            login_user(account)
            return redirect(url_for("user"))

        return render_template("login.html")

    @application.route("/admin_login", methods=["GET", "POST"])
    def admin_login():
        if current_user.is_authenticated and current_user.is_admin:
            return redirect(url_for("admin"))

        if request.method == "POST":
            username = request.form.get("username", "").strip()
            password = request.form.get("password", "")

            account = User.query.filter_by(username=username, is_admin=True).first()
            if account is None or not account.check_password(password):
                return render_template(
                    "admin_login.html",
                    error="Wrong admin username or password.",
                    username=username,
                ), 401

            session.clear()
            login_user(account)
            return redirect(url_for("admin"))

        return render_template("admin_login.html")

    @application.route("/user", methods=["GET"])
    @login_required
    def user():
        if current_user.is_admin:
            return redirect(url_for("admin"))
        return render_template("user.html", username=current_user.username)

    @application.route("/admin", methods=["GET"])
    @admin_required
    def admin():
        users = (
            User.query.filter_by(is_admin=False)
            .order_by(User.username.asc())
            .all()
        )
        return render_template(
            "admin.html", username=current_user.username, users=users
        )

    @application.route("/admin/reset_password", methods=["GET", "POST"])
    @admin_required
    def reset_password():
        users = (
            User.query.filter_by(is_admin=False)
            .order_by(User.username.asc())
            .all()
        )

        if request.method == "POST":
            target_username = request.form.get("username", "").strip()
            new_password = request.form.get("password", "")

            if not target_username:
                return render_template(
                    "admin_reset.html",
                    users=users,
                    error="Please enter a username.",
                ), 400

            password_error = validate_password(new_password)
            if password_error:
                return render_template(
                    "admin_reset.html",
                    users=users,
                    error=password_error,
                    target_username=target_username,
                ), 400

            target_user = User.query.filter_by(
                username=target_username, is_admin=False
            ).first()
            if target_user is None:
                return render_template(
                    "admin_reset.html",
                    users=users,
                    error=f"User '{target_username}' was not found.",
                    target_username=target_username,
                ), 404

            target_user.set_password(new_password)
            db.session.commit()

            return render_template(
                "admin_reset.html",
                users=users,
                success=f"Password for '{target_username}' has been reset.",
            )

        return render_template("admin_reset.html", users=users)

    @application.route("/logout", methods=["POST"])
    @login_required
    def logout():
        logout_user()
        session.clear()
        flash("You have been logged out.", "success")
        return redirect(url_for("index"))

    with application.app_context():
        db.create_all()
        seed_default_admin()

    return application


app = create_app()


if __name__ == "__main__":
    debug_mode = os.environ.get("FLASK_DEBUG", "0") == "1"
    app.run(debug=debug_mode)
