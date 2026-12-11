import os
import re
import secrets
import sqlite3
from functools import wraps

import click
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
from flask_wtf.csrf import CSRFProtect
from werkzeug.security import check_password_hash, generate_password_hash

import db

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
USERNAME_PATTERN = re.compile(r"^[A-Za-z0-9_.-]{3,32}$")
MIN_PASSWORD_LENGTH = 8
DUMMY_PASSWORD_HASH = generate_password_hash("dummy-password-for-timing-mitigation")

csrf = CSRFProtect()


def _load_or_create_secret_key() -> str:
    """Load SECRET_KEY from environment or persist a generated key locally."""
    env_key = os.environ.get("SECRET_KEY")
    if env_key:
        return env_key

    instance_dir = os.path.join(BASE_DIR, "instance")
    os.makedirs(instance_dir, exist_ok=True)
    key_file = os.path.join(instance_dir, ".secret_key")
    if os.path.exists(key_file):
        with open(key_file, "r", encoding="utf-8") as f:
            stored = f.read().strip()
            if stored:
                return stored

    generated = secrets.token_hex(32)
    with open(key_file, "w", encoding="utf-8") as f:
        f.write(generated)
    return generated


def _validate_username(username: str) -> str | None:
    if not username:
        return "Username is required."
    if not USERNAME_PATTERN.match(username):
        return (
            "Username must be 3-32 characters and contain only letters, "
            "numbers, underscores, hyphens, or dots."
        )
    return None


def _validate_password(password: str) -> str | None:
    if not password:
        return "Password is required."
    if len(password) < MIN_PASSWORD_LENGTH:
        return f"Password must be at least {MIN_PASSWORD_LENGTH} characters long."
    return None


def create_app(test_config: dict | None = None) -> Flask:
    app = Flask(__name__)

    app.config.update(
        SECRET_KEY=_load_or_create_secret_key(),
        DATABASE=os.environ.get("DATABASE_PATH", db.DEFAULT_DB_PATH),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("FLASK_ENV") == "production",
        WTF_CSRF_TIME_LIMIT=3600,
    )

    if test_config:
        app.config.update(test_config)

    csrf.init_app(app)

    db_path = app.config["DATABASE"]
    db.init_db(db_path)

    if not app.config.get("TESTING"):
        created_admin = db.ensure_default_admin(db_path)
        if created_admin:
            admin_user, admin_pass = created_admin
            print(
                "\n"
                + "=" * 60
                + "\nInitial admin account created (no admin existed in DB):\n"
                + f"  Username: {admin_user}\n"
                + f"  Password: {admin_pass}\n"
                + "Set ADMIN_USERNAME / ADMIN_PASSWORD env vars or run "
                + "`flask create-admin` to manage admin accounts.\n"
                + "=" * 60
                + "\n"
            )

    @app.before_request
    def load_logged_in_user():
        """Load the current authenticated user from the persistent database."""
        g.user = None
        user_id = session.get("user_id")
        session_version = session.get("session_version")
        if user_id is None:
            return

        user = db.get_user_by_id(user_id, db_path=app.config["DATABASE"])
        if (
            user is None
            or user["session_version"] != session_version
            or user["role"] != session.get("role")
        ):
            session.clear()
            return

        g.user = user

    @app.after_request
    def add_security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault(
            "Referrer-Policy", "strict-origin-when-cross-origin"
        )
        return response

    def user_required(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if g.user is None:
                flash("Please log in to access your user panel.", "error")
                return redirect(url_for("login"))
            if g.user["role"] != "user":
                return redirect(url_for("admin"))
            return view(*args, **kwargs)

        return wrapped

    def admin_required(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if g.user is None:
                flash("Please log in as an administrator.", "error")
                return redirect(url_for("admin_login"))
            if g.user["role"] != "admin":
                abort(403)
            return view(*args, **kwargs)

        return wrapped

    def _authenticate(username: str, password: str, expected_role: str):
        user = db.get_user_by_username(username, db_path=app.config["DATABASE"])
        if user is None:
            check_password_hash(DUMMY_PASSWORD_HASH, password)
            return None
        if not check_password_hash(user["password_hash"], password):
            return None
        if user["role"] != expected_role:
            return None
        return user

    def _start_session(user: dict) -> None:
        session.clear()
        session["user_id"] = user["id"]
        session["username"] = user["username"]
        session["role"] = user["role"]
        session["session_version"] = user["session_version"]

    @app.route("/")
    def index():
        return render_template("index.html", current_user=g.user)

    @app.route("/create_user", methods=["GET", "POST"])
    def create_user():
        error = None
        if request.method == "POST":
            username = request.form.get("username", "").strip()
            password = request.form.get("password", "")

            error = _validate_username(username) or _validate_password(password)
            if error is None:
                try:
                    db.create_user(
                        username=username,
                        password=password,
                        role="user",
                        db_path=app.config["DATABASE"],
                    )
                except sqlite3.IntegrityError:
                    error = "That username is already taken. Please choose another."
                else:
                    flash(
                        f"Account '{username}' created successfully. You can now log in.",
                        "success",
                    )
                    return redirect(url_for("login"))

        return render_template("create_user.html", error=error)

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if g.user is not None:
            if g.user["role"] == "user":
                return redirect(url_for("user"))
            return redirect(url_for("admin"))

        error = None
        if request.method == "POST":
            username = request.form.get("username", "").strip()
            password = request.form.get("password", "")

            if not username or not password:
                error = "Please enter both username and password."
            else:
                authenticated = _authenticate(username, password, expected_role="user")
                if authenticated is None:
                    error = "Invalid username or password."
                else:
                    _start_session(authenticated)
                    return redirect(url_for("user"))

        return render_template("login.html", error=error)

    @app.route("/admin_login", methods=["GET", "POST"])
    def admin_login():
        if g.user is not None:
            if g.user["role"] == "admin":
                return redirect(url_for("admin"))
            return redirect(url_for("user"))

        error = None
        if request.method == "POST":
            username = request.form.get("username", "").strip()
            password = request.form.get("password", "")

            if not username or not password:
                error = "Please enter both username and password."
            else:
                authenticated = _authenticate(username, password, expected_role="admin")
                if authenticated is None:
                    error = "Invalid username or password."
                else:
                    _start_session(authenticated)
                    return redirect(url_for("admin"))

        return render_template("admin_login.html", error=error)

    @app.route("/user", methods=["GET"])
    @user_required
    def user():
        return render_template("user.html", username=g.user["username"], user=g.user)

    @app.route("/admin", methods=["GET"])
    @admin_required
    def admin():
        users = db.list_users_by_role("user", db_path=app.config["DATABASE"])
        return render_template(
            "admin.html",
            username=g.user["username"],
            user_count=len(users),
        )

    @app.route("/reset_password", methods=["GET", "POST"])
    @admin_required
    def reset_password():
        error = None
        success = None
        if request.method == "POST":
            target_username = request.form.get("username", "").strip()
            new_password = request.form.get("password", "")

            if not target_username:
                error = "Please enter a username."
            else:
                error = _validate_password(new_password)

            if error is None:
                updated = db.update_user_password(
                    username=target_username,
                    new_password=new_password,
                    role="user",
                    db_path=app.config["DATABASE"],
                )
                if not updated:
                    error = f"User account '{target_username}' was not found."
                else:
                    success = f"Password for user '{target_username}' has been reset."

        users = db.list_users_by_role("user", db_path=app.config["DATABASE"])
        return render_template(
            "reset_panel.html",
            error=error,
            success=success,
            users=users,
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
                "index.html",
                current_user=g.user,
                error="Access denied. Administrator privileges are required.",
            ),
            403,
        )

    @app.cli.command("init-db")
    def init_db_command():
        """Initialize the persistent database."""
        db.init_db(app.config["DATABASE"])
        click.echo(f"Initialized database at {app.config['DATABASE']}")

    @app.cli.command("create-admin")
    @click.option("--username", prompt=True, help="Admin username")
    @click.option(
        "--password",
        prompt=True,
        hide_input=True,
        confirmation_prompt=True,
        help="Admin password",
    )
    def create_admin_command(username: str, password: str):
        """Create a new administrator account."""
        err = _validate_username(username.strip()) or _validate_password(password)
        if err:
            raise click.ClickException(err)
        try:
            db.create_user(
                username.strip(),
                password,
                role="admin",
                db_path=app.config["DATABASE"],
            )
        except sqlite3.IntegrityError as exc:
            raise click.ClickException(
                f"Username '{username.strip()}' already exists."
            ) from exc
        click.echo(f"Admin account '{username.strip()}' created successfully.")

    return app


app = create_app()

if __name__ == "__main__":
    app.run(
        host="127.0.0.1",
        port=int(os.environ.get("PORT", "5000")),
        debug=os.environ.get("FLASK_DEBUG", "0") == "1",
    )
