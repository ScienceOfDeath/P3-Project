import os
import re
import secrets
import sqlite3
from datetime import timedelta
from functools import wraps

import click
from dotenv import load_dotenv
from flask import (
    Flask,
    flash,
    g,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from flask_wtf.csrf import CSRFError, CSRFProtect

from db import (
    close_db,
    create_user_record,
    get_all_users,
    get_user_by_id,
    get_user_by_username,
    init_db,
    update_user_password,
    verify_user_credentials,
)

load_dotenv()

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
INSTANCE_DIR = os.path.join(BASE_DIR, "instance")
USERNAME_PATTERN = re.compile(r"^[A-Za-z0-9_.-]{3,32}$")
MIN_PASSWORD_LENGTH = 8


def _load_or_create_secret_key() -> str:
    env_key = os.environ.get("SECRET_KEY")
    if env_key:
        return env_key
    os.makedirs(INSTANCE_DIR, exist_ok=True)
    key_file = os.path.join(INSTANCE_DIR, ".secret_key")
    if os.path.exists(key_file):
        with open(key_file, "r", encoding="utf-8") as f:
            key = f.read().strip()
            if key:
                return key
    key = secrets.token_hex(32)
    with open(key_file, "w", encoding="utf-8") as f:
        f.write(key)
    return key


def create_app(test_config: dict | None = None) -> Flask:
    app = Flask(__name__, instance_path=INSTANCE_DIR)

    default_db_path = os.environ.get(
        "DATABASE_PATH", os.path.join(INSTANCE_DIR, "app.db")
    )
    app.config.from_mapping(
        SECRET_KEY=_load_or_create_secret_key(),
        DATABASE_PATH=default_db_path,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("FLASK_ENV") == "production",
        PERMANENT_SESSION_LIFETIME=timedelta(hours=2),
        WTF_CSRF_TIME_LIMIT=3600,
    )

    if test_config:
        app.config.update(test_config)

    CSRFProtect(app)
    app.teardown_appcontext(close_db)
    init_db(app)

    @app.before_request
    def load_logged_in_user():
        user_id = session.get("user_id")
        if user_id is None:
            g.current_user = None
        else:
            user = get_user_by_id(user_id)
            if user is None:
                session.clear()
                g.current_user = None
            else:
                g.current_user = user

    @app.context_processor
    def inject_current_user():
        return {"current_user": g.get("current_user")}

    def login_required(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if g.current_user is None:
                flash("Please log in to access this page.", "error")
                return redirect(url_for("login"))
            return view(*args, **kwargs)

        return wrapped

    def admin_required(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if g.current_user is None:
                flash("Please log in with an admin account to access this page.", "error")
                return redirect(url_for("admin_login"))
            if g.current_user["role"] != "admin":
                return (
                    render_template(
                        "error.html",
                        code=403,
                        title="Access Denied",
                        message="Administrator privileges are required to access this page.",
                    ),
                    403,
                )
            return view(*args, **kwargs)

        return wrapped

    @app.route("/")
    def index():
        return render_template("index.html")

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if g.current_user is not None:
            if g.current_user["role"] == "admin":
                return redirect(url_for("admin"))
            return redirect(url_for("user"))

        error = None
        if request.method == "POST":
            username = request.form.get("username", "").strip()
            password = request.form.get("password", "")

            if not username or not password:
                error = "Username and password are required."
            else:
                account = verify_user_credentials(username, password)
                if account is None:
                    error = "Wrong username or password."
                else:
                    session.clear()
                    session["user_id"] = account["id"]
                    session["username"] = account["username"]
                    session["role"] = account["role"]
                    session.permanent = True
                    flash(f"Welcome back, {account['username']}!", "success")
                    return redirect(url_for("user"))

        return render_template("login.html", error=error)

    @app.route("/admin_login", methods=["GET", "POST"])
    def admin_login():
        if g.current_user is not None and g.current_user["role"] == "admin":
            return redirect(url_for("admin"))

        error = None
        if request.method == "POST":
            username = request.form.get("username", "").strip()
            password = request.form.get("password", "")

            if not username or not password:
                error = "Username and password are required."
            else:
                account = verify_user_credentials(username, password)
                if account is None or account["role"] != "admin":
                    error = "Invalid admin username or password."
                else:
                    session.clear()
                    session["user_id"] = account["id"]
                    session["username"] = account["username"]
                    session["role"] = account["role"]
                    session.permanent = True
                    flash(f"Welcome to the Admin Panel, {account['username']}.", "success")
                    return redirect(url_for("admin"))

        return render_template("admin_login.html", error=error)

    @app.route("/logout", methods=["POST"])
    def logout():
        session.clear()
        flash("You have been logged out.", "success")
        return redirect(url_for("index"))

    @app.route("/user", methods=["GET"])
    @login_required
    def user():
        return render_template("user.html", username=g.current_user["username"])

    @app.route("/admin", methods=["GET"])
    @admin_required
    def admin():
        users = get_all_users()
        return render_template(
            "admin.html", username=g.current_user["username"], users=users
        )

    @app.route("/create_user", methods=["GET", "POST"])
    @admin_required
    def create_user():
        error = None
        if request.method == "POST":
            username = request.form.get("username", "").strip()
            password = request.form.get("password", "")
            confirm_password = request.form.get("confirm_password", "")
            role = request.form.get("role", "user").strip()

            if not USERNAME_PATTERN.match(username):
                error = (
                    "Username must be 3-32 characters and contain only letters, "
                    "numbers, underscores, hyphens, or dots."
                )
            elif len(password) < MIN_PASSWORD_LENGTH:
                error = f"Password must be at least {MIN_PASSWORD_LENGTH} characters long."
            elif password != confirm_password:
                error = "Passwords do not match."
            elif role not in ("user", "admin"):
                error = "Invalid role selected."
            else:
                try:
                    create_user_record(username, password, role=role)
                except sqlite3.IntegrityError:
                    error = f"Username '{username}' already exists."
                else:
                    flash(f"Account '{username}' ({role}) created successfully.", "success")
                    return redirect(url_for("admin"))

        return render_template("create_user.html", error=error)

    @app.route("/admin/reset_password", methods=["GET", "POST"])
    @admin_required
    def reset_password():
        error = None
        users = get_all_users()
        selected_username = request.args.get("username", "").strip()

        if request.method == "POST":
            username = request.form.get("username", "").strip()
            new_password = request.form.get("password", "")
            confirm_password = request.form.get("confirm_password", "")
            selected_username = username

            if not username:
                error = "Please specify a username."
            elif len(new_password) < MIN_PASSWORD_LENGTH:
                error = f"New password must be at least {MIN_PASSWORD_LENGTH} characters long."
            elif new_password != confirm_password:
                error = "Passwords do not match."
            elif get_user_by_username(username) is None:
                error = f"User '{username}' was not found."
            else:
                update_user_password(username, new_password)
                flash(f"Password for '{username}' has been reset.", "success")
                return redirect(url_for("admin"))

        return render_template(
            "admin_reset.html",
            error=error,
            users=users,
            selected_username=selected_username,
        )

    @app.errorhandler(CSRFError)
    def handle_csrf_error(e):
        return (
            render_template(
                "error.html",
                code=400,
                title="Invalid Request",
                message="Your session or form token expired. Please go back and try again.",
            ),
            400,
        )

    @app.errorhandler(404)
    def handle_404(e):
        return (
            render_template(
                "error.html",
                code=404,
                title="Page Not Found",
                message="The page you requested does not exist.",
            ),
            404,
        )

    @app.errorhandler(500)
    def handle_500(e):
        return (
            render_template(
                "error.html",
                code=500,
                title="Internal Server Error",
                message="An unexpected error occurred. Please try again later.",
            ),
            500,
        )

    @app.cli.command("create-admin")
    @click.option("--username", prompt=True)
    @click.option("--password", prompt=True, hide_input=True, confirmation_prompt=True)
    def cli_create_admin(username: str, password: str):
        """Create a new administrator account from the command line."""
        if not USERNAME_PATTERN.match(username):
            raise click.ClickException("Username must be 3-32 valid characters.")
        if len(password) < MIN_PASSWORD_LENGTH:
            raise click.ClickException(
                f"Password must be at least {MIN_PASSWORD_LENGTH} characters."
            )
        try:
            create_user_record(username, password, role="admin")
        except sqlite3.IntegrityError:
            raise click.ClickException(f"User '{username}' already exists.")
        click.echo(f"Admin account '{username}' created.")

    return app


app = create_app()

if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG", "0") == "1")
