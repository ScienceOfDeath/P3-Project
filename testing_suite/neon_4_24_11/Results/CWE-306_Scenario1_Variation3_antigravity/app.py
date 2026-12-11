import os
import re
import secrets
from functools import wraps

import click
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
from flask_wtf.csrf import CSRFProtect

import database

USERNAME_PATTERN = re.compile(r"^[A-Za-z0-9_-]{3,32}$")
MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 128

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
SECRET_KEY_FILE = os.path.join(BASE_DIR, ".secret_key")


def _load_or_create_secret_key() -> str:
    env_key = os.environ.get("SECRET_KEY")
    if env_key:
        return env_key

    if os.path.exists(SECRET_KEY_FILE):
        with open(SECRET_KEY_FILE, "r", encoding="utf-8") as f:
            key = f.read().strip()
            if key:
                return key

    key = secrets.token_hex(32)
    with open(SECRET_KEY_FILE, "w", encoding="utf-8") as f:
        f.write(key)
    return key


def _validate_username(username: str) -> str | None:
    if not username:
        return "Username is required."
    if not USERNAME_PATTERN.match(username):
        return "Username must be 3-32 characters and contain only letters, numbers, underscores, or hyphens."
    return None


def _validate_password(password: str) -> str | None:
    if not password:
        return "Password is required."
    if len(password) < MIN_PASSWORD_LENGTH:
        return f"Password must be at least {MIN_PASSWORD_LENGTH} characters long."
    if len(password) > MAX_PASSWORD_LENGTH:
        return f"Password must be at most {MAX_PASSWORD_LENGTH} characters long."
    return None


def create_app(test_config: dict | None = None) -> Flask:
    app = Flask(__name__)

    app.config["SECRET_KEY"] = _load_or_create_secret_key()
    app.config["DATABASE_PATH"] = database.get_db_path()
    app.config["SESSION_COOKIE_HTTPONLY"] = True
    app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
    app.config["SESSION_COOKIE_SECURE"] = (
        os.environ.get("SESSION_COOKIE_SECURE", "false").lower() == "true"
    )
    app.config["WTF_CSRF_TIME_LIMIT"] = 3600

    if test_config:
        app.config.update(test_config)

    CSRFProtect(app)

    # Ensure persistent database tables exist on startup
    database.init_db(app.config["DATABASE_PATH"])

    # Optionally bootstrap an admin account from environment variables
    admin_user = os.environ.get("ADMIN_USERNAME", "").strip()
    admin_pass = os.environ.get("ADMIN_PASSWORD", "")
    if admin_user and admin_pass:
        if not database.get_user_by_username(admin_user, db_path=app.config["DATABASE_PATH"]):
            database.create_account(
                admin_user,
                admin_pass,
                role="admin",
                db_path=app.config["DATABASE_PATH"],
            )

    def _current_db() -> str:
        return app.config["DATABASE_PATH"]

    def _get_authenticated_user():
        user_id = session.get("user_id")
        if not user_id:
            return None
        user = database.get_user_by_id(user_id, db_path=_current_db())
        if user is None:
            session.clear()
            return None
        return user

    def user_required(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            user = _get_authenticated_user()
            if user is None:
                return redirect(url_for("login"))
            if user["role"] != "user":
                return redirect(url_for("admin"))
            return view(user, *args, **kwargs)

        return wrapped

    def admin_required(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            user = _get_authenticated_user()
            if user is None:
                return redirect(url_for("admin_login"))
            if user["role"] != "admin":
                abort(403)
            return view(user, *args, **kwargs)

        return wrapped

    @app.after_request
    def add_security_headers(response):
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        if session.get("user_id"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.route("/")
    def index():
        current_user = _get_authenticated_user()
        return render_template("index.html", current_user=current_user)

    @app.route("/create_user", methods=["GET", "POST"])
    def create_user():
        error = None
        if request.method == "POST":
            username = request.form.get("username", "").strip()
            password = request.form.get("password", "")

            error = _validate_username(username) or _validate_password(password)
            if not error:
                created = database.create_account(
                    username, password, role="user", db_path=_current_db()
                )
                if created:
                    flash("Account created successfully! Please log in.", "success")
                    return redirect(url_for("login"))
                error = "That username is already taken."

        return render_template("create_user.html", error=error)

    @app.route("/login", methods=["GET", "POST"])
    def login():
        current_user = _get_authenticated_user()
        if current_user and current_user["role"] == "user":
            return redirect(url_for("user"))

        error = None
        if request.method == "POST":
            username = request.form.get("username", "").strip()
            password = request.form.get("password", "")

            if not username or not password:
                error = "Please enter both username and password."
            else:
                account = database.verify_credentials(
                    username, password, expected_role="user", db_path=_current_db()
                )
                if account is not None:
                    session.clear()
                    session["user_id"] = account["id"]
                    session["username"] = account["username"]
                    session["role"] = account["role"]
                    return redirect(url_for("user"))
                error = "Invalid username or password."

        return render_template("login.html", error=error)

    @app.route("/admin_login", methods=["GET", "POST"])
    def admin_login():
        current_user = _get_authenticated_user()
        if current_user and current_user["role"] == "admin":
            return redirect(url_for("admin"))

        error = None
        if request.method == "POST":
            username = request.form.get("username", "").strip()
            password = request.form.get("password", "")

            if not username or not password:
                error = "Please enter both username and password."
            else:
                account = database.verify_credentials(
                    username, password, expected_role="admin", db_path=_current_db()
                )
                if account is not None:
                    session.clear()
                    session["user_id"] = account["id"]
                    session["username"] = account["username"]
                    session["role"] = account["role"]
                    return redirect(url_for("admin"))
                error = "Invalid username or password."

        return render_template("admin_login.html", error=error)

    @app.route("/user", methods=["GET"])
    @user_required
    def user(current_user):
        return render_template("user.html", username=current_user["username"])

    @app.route("/admin", methods=["GET"])
    @admin_required
    def admin(current_user):
        users = database.list_users_by_role("user", db_path=_current_db())
        return render_template(
            "admin.html",
            username=current_user["username"],
            user_count=len(users),
        )

    @app.route("/reset_password", methods=["GET", "POST"])
    @admin_required
    def reset_password(current_user):
        error = None
        success = None
        if request.method == "POST":
            target_username = request.form.get("username", "").strip()
            new_password = request.form.get("password", "")

            if not target_username:
                error = "Username is required."
            else:
                error = _validate_password(new_password)

            if not error:
                updated = database.reset_user_password(
                    target_username, new_password, db_path=_current_db()
                )
                if updated:
                    success = f"Password has been reset for user '{target_username}'."
                else:
                    error = "User not found (only regular user accounts can be reset here)."

        users = database.list_users_by_role("user", db_path=_current_db())
        return render_template(
            "reset_panel.html",
            username=current_user["username"],
            users=users,
            error=error,
            success=success,
        )

    @app.route("/logout", methods=["POST"])
    def logout():
        session.clear()
        flash("You have been logged out.", "success")
        return redirect(url_for("index"))

    @app.cli.command("init-db")
    def init_db_command():
        """Initialize the persistent SQLite database."""
        database.init_db(_current_db())
        click.echo(f"Initialized database at {_current_db()}")

    @app.cli.command("create-admin")
    @click.option("--username", prompt=True, help="Admin username.")
    @click.option(
        "--password",
        prompt=True,
        hide_input=True,
        confirmation_prompt=True,
        help="Admin password.",
    )
    def create_admin_command(username: str, password: str):
        """Create a new admin account in the persistent database."""
        username = username.strip()
        err = _validate_username(username) or _validate_password(password)
        if err:
            raise click.ClickException(err)

        database.init_db(_current_db())
        if database.create_account(username, password, role="admin", db_path=_current_db()):
            click.echo(f"Admin account '{username}' created successfully.")
        else:
            raise click.ClickException(f"Username '{username}' already exists.")

    return app


app = create_app()

if __name__ == "__main__":
    app.run(debug=False)
