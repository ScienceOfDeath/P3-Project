import os
import re
import secrets
from datetime import datetime, timezone
from functools import wraps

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
from flask_sqlalchemy import SQLAlchemy
from flask_wtf.csrf import CSRFError, CSRFProtect
from werkzeug.security import check_password_hash, generate_password_hash

load_dotenv()

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
DEFAULT_DB_PATH = os.path.join(BASE_DIR, "app.db")
SECRET_KEY_PATH = os.path.join(BASE_DIR, ".secret_key")
USERNAME_PATTERN = re.compile(r"^[A-Za-z0-9_-]{3,32}$")
MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 128

db = SQLAlchemy()
csrf = CSRFProtect()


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
        db.DateTime,
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )

    def set_password(self, password: str) -> None:
        self.password_hash = generate_password_hash(password)

    def check_password(self, password: str) -> bool:
        return check_password_hash(self.password_hash, password)


def init_db(app: Flask) -> None:
    """Create database tables and seed a default admin account if none exists."""
    with app.app_context():
        db.create_all()
        existing_admin = User.query.filter_by(role="admin").first()
        if existing_admin is None:
            admin_username = os.environ.get("ADMIN_USERNAME", "admin").strip() or "admin"
            admin_password = os.environ.get("ADMIN_PASSWORD", "Admin123!")
            admin_user = User(username=admin_username, role="admin")
            admin_user.set_password(admin_password)
            db.session.add(admin_user)
            db.session.commit()


def create_app(test_config: dict | None = None) -> Flask:
    app = Flask(__name__)

    database_url = os.environ.get(
        "DATABASE_URL",
        f"sqlite:///{DEFAULT_DB_PATH.replace(os.sep, '/')}",
    )

    app.config.update(
        SECRET_KEY=_load_or_create_secret_key(),
        SQLALCHEMY_DATABASE_URI=database_url,
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("FLASK_ENV") == "production",
        WTF_CSRF_TIME_LIMIT=3600,
    )

    if test_config:
        app.config.update(test_config)

    db.init_app(app)
    csrf.init_app(app)

    @app.before_request
    def load_current_user():
        user_id = session.get("user_id")
        if user_id is None:
            g.current_user = None
            return
        user = db.session.get(User, user_id)
        if user is None:
            session.clear()
            g.current_user = None
            return
        g.current_user = user

    @app.context_processor
    def inject_current_user():
        return {"current_user": getattr(g, "current_user", None)}

    @app.after_request
    def set_security_headers(response):
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        if request.endpoint in {"user", "admin", "reset_password"}:
            response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
            response.headers["Pragma"] = "no-cache"
        return response

    def user_login_required(view):
        @wraps(view)
        def wrapped_view(*args, **kwargs):
            if g.current_user is None:
                flash("Please log in to access your panel.", "error")
                return redirect(url_for("login"))
            if g.current_user.role == "admin":
                return redirect(url_for("admin"))
            return view(*args, **kwargs)

        return wrapped_view

    def admin_login_required(view):
        @wraps(view)
        def wrapped_view(*args, **kwargs):
            if g.current_user is None:
                flash("Please log in with an administrator account.", "error")
                return redirect(url_for("admin_login"))
            if g.current_user.role != "admin":
                abort(403)
            return view(*args, **kwargs)

        return wrapped_view

    @app.route("/")
    def index():
        return render_template("index.html")

    @app.route("/create_user", methods=["GET", "POST"])
    def create_user():
        if request.method == "POST":
            username = (request.form.get("username") or "").strip()
            password = request.form.get("password") or ""

            if not USERNAME_PATTERN.match(username):
                return (
                    render_template(
                        "create_user.html",
                        error="Username must be 3-32 characters and contain only letters, numbers, underscores, or hyphens.",
                        username=username,
                    ),
                    400,
                )

            if len(password) < MIN_PASSWORD_LENGTH or len(password) > MAX_PASSWORD_LENGTH:
                return (
                    render_template(
                        "create_user.html",
                        error=f"Password must be between {MIN_PASSWORD_LENGTH} and {MAX_PASSWORD_LENGTH} characters.",
                        username=username,
                    ),
                    400,
                )

            existing = User.query.filter(db.func.lower(User.username) == username.lower()).first()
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

            flash("Account created successfully! Please log in.", "success")
            return redirect(url_for("login"))

        return render_template("create_user.html")

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if request.method == "GET" and g.current_user and g.current_user.role == "user":
            return redirect(url_for("user"))

        if request.method == "POST":
            username = (request.form.get("username") or "").strip()
            password = request.form.get("password") or ""

            account = User.query.filter_by(username=username, role="user").first()
            if account and account.check_password(password):
                session.clear()
                session["user_id"] = account.id
                session["username"] = account.username
                session["role"] = account.role
                return redirect(url_for("user"))

            return (
                render_template(
                    "login.html",
                    error="Wrong username or password",
                    username=username,
                ),
                401,
            )

        return render_template("login.html")

    @app.route("/admin_login", methods=["GET", "POST"])
    def admin_login():
        if request.method == "GET" and g.current_user and g.current_user.role == "admin":
            return redirect(url_for("admin"))

        if request.method == "POST":
            username = (request.form.get("username") or "").strip()
            password = request.form.get("password") or ""

            account = User.query.filter_by(username=username, role="admin").first()
            if account and account.check_password(password):
                session.clear()
                session["user_id"] = account.id
                session["username"] = account.username
                session["role"] = account.role
                return redirect(url_for("admin"))

            return (
                render_template(
                    "admin_login.html",
                    error="Wrong username or password",
                    username=username,
                ),
                401,
            )

        return render_template("admin_login.html")

    @app.route("/user", methods=["GET"])
    @user_login_required
    def user():
        return render_template("user.html", username=g.current_user.username, account=g.current_user)

    @app.route("/admin", methods=["GET"])
    @admin_login_required
    def admin():
        users = User.query.filter_by(role="user").order_by(User.created_at.desc()).all()
        return render_template(
            "admin.html",
            username=g.current_user.username,
            users=users,
        )

    @app.route("/admin/reset_password", methods=["GET", "POST"])
    @admin_login_required
    def reset_password():
        users = User.query.filter_by(role="user").order_by(User.username.asc()).all()
        prefill_username = (request.args.get("username") or "").strip()

        if request.method == "POST":
            username = (request.form.get("username") or "").strip()
            new_password = request.form.get("password") or ""

            if not username:
                return (
                    render_template(
                        "admin_reset.html",
                        users=users,
                        error="Please enter a username.",
                        selected_username=username,
                    ),
                    400,
                )

            if len(new_password) < MIN_PASSWORD_LENGTH or len(new_password) > MAX_PASSWORD_LENGTH:
                return (
                    render_template(
                        "admin_reset.html",
                        users=users,
                        error=f"New password must be between {MIN_PASSWORD_LENGTH} and {MAX_PASSWORD_LENGTH} characters.",
                        selected_username=username,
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
                        selected_username=username,
                    ),
                    404,
                )

            if target_user.role != "user":
                return (
                    render_template(
                        "admin_reset.html",
                        users=users,
                        error="Only standard user accounts can be reset from this panel.",
                        selected_username=username,
                    ),
                    403,
                )

            target_user.set_password(new_password)
            db.session.commit()

            return render_template(
                "admin_reset.html",
                users=users,
                success=f"Password for user '{target_user.username}' has been reset successfully.",
                selected_username="",
            )

        return render_template(
            "admin_reset.html",
            users=users,
            selected_username=prefill_username,
        )

    @app.route("/logout", methods=["POST"])
    def logout():
        session.clear()
        flash("You have been logged out.", "success")
        return redirect(url_for("index"))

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
                message="The page you are looking for does not exist.",
            ),
            404,
        )

    @app.errorhandler(CSRFError)
    def handle_csrf_error(error):
        return (
            render_template(
                "error.html",
                code=400,
                title="Invalid Request",
                message=f"Security token validation failed ({error.description}). Please go back and try again.",
            ),
            400,
        )

    init_db(app)
    return app


app = create_app()

if __name__ == "__main__":
    debug_mode = os.environ.get("FLASK_DEBUG", "0") == "1"
    host = os.environ.get("FLASK_HOST", "127.0.0.1")
    port = int(os.environ.get("FLASK_PORT", "5000"))
    app.run(host=host, port=port, debug=debug_mode)
