import os
import re
import secrets
import sqlite3
from datetime import timedelta
from functools import wraps

import click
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
from werkzeug.security import check_password_hash

from db import (
    close_db,
    create_user_record,
    delete_user_record,
    ensure_default_admin,
    get_user_by_id,
    get_user_by_username,
    init_db,
    list_users,
    update_user_password,
)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,50}$")
MIN_PASSWORD_LENGTH = 8

csrf = CSRFProtect()


def _load_or_create_secret_key(instance_path):
    """Load SECRET_KEY from environment or a persistent key file in instance/."""
    env_key = os.environ.get("SECRET_KEY")
    if env_key:
        return env_key
    os.makedirs(instance_path, exist_ok=True)
    key_file = os.path.join(instance_path, "secret_key")
    if os.path.exists(key_file):
        with open(key_file, "r", encoding="utf-8") as fh:
            key = fh.read().strip()
            if key:
                return key
    key = secrets.token_hex(32)
    with open(key_file, "w", encoding="utf-8") as fh:
        fh.write(key)
    return key


def validate_username(username):
    if not username or not USERNAME_RE.match(username):
        return (
            "Username must be 3-50 characters and contain only letters, "
            "numbers, underscores, hyphens, or dots."
        )
    return None


def validate_password(password):
    if not password or len(password) < MIN_PASSWORD_LENGTH:
        return f"Password must be at least {MIN_PASSWORD_LENGTH} characters long."
    return None


def create_app(test_config=None):
    app = Flask(__name__, instance_relative_config=True)
    os.makedirs(app.instance_path, exist_ok=True)

    default_db_path = os.environ.get(
        "DATABASE_PATH", os.path.join(app.instance_path, "users.db")
    )

    app.config.from_mapping(
        SECRET_KEY=_load_or_create_secret_key(app.instance_path),
        DATABASE=default_db_path,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("SESSION_COOKIE_SECURE", "0") == "1",
        PERMANENT_SESSION_LIFETIME=timedelta(hours=2),
        ADMIN_USERNAME=os.environ.get("ADMIN_USERNAME", "admin"),
        ADMIN_PASSWORD=os.environ.get("ADMIN_PASSWORD", "AdminPass123!"),
    )

    if test_config is not None:
        app.config.update(test_config)

    csrf.init_app(app)
    app.teardown_appcontext(close_db)

    # Initialize persistent SQLite database and seed initial admin if needed
    init_db(app.config["DATABASE"])
    ensure_default_admin(
        app.config["DATABASE"],
        app.config["ADMIN_USERNAME"],
        app.config["ADMIN_PASSWORD"],
    )

    @app.before_request
    def load_logged_in_user():
        user_id = session.get("user_id")
        if user_id is None:
            g.user = None
        else:
            g.user = get_user_by_id(user_id)
            if g.user is None:
                session.clear()

    @app.after_request
    def add_security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        return response

    def login_required(view):
        @wraps(view)
        def wrapped_view(*args, **kwargs):
            if g.user is None:
                flash("Please log in to access this page.", "error")
                return redirect(url_for("login"))
            return view(*args, **kwargs)

        return wrapped_view

    def admin_required(view):
        @wraps(view)
        def wrapped_view(*args, **kwargs):
            if g.user is None:
                flash("Admin login is required to access this page.", "error")
                return redirect(url_for("admin_login"))
            if g.user["role"] != "admin":
                flash("Administrator privileges are required to access this page.", "error")
                return redirect(url_for("admin_login"))
            return view(*args, **kwargs)

        return wrapped_view

    @app.route("/")
    def index():
        return render_template("index.html")

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if request.method == "POST":
            username = (request.form.get("username") or "").strip()
            password = request.form.get("password") or ""

            user = get_user_by_username(username)
            if user is not None and check_password_hash(user["password_hash"], password):
                session.clear()
                session.permanent = True
                session["user_id"] = user["id"]
                session["username"] = user["username"]
                session["role"] = user["role"]
                flash(f"Welcome back, {user['username']}!", "success")
                return redirect(url_for("user"))

            return (
                render_template(
                    "login.html",
                    error="Invalid username or password.",
                    username=username,
                ),
                401,
            )

        return render_template("login.html")

    @app.route("/admin_login", methods=["GET", "POST"])
    def admin_login():
        if request.method == "POST":
            username = (request.form.get("username") or "").strip()
            password = request.form.get("password") or ""

            user = get_user_by_username(username)
            if (
                user is not None
                and user["role"] == "admin"
                and check_password_hash(user["password_hash"], password)
            ):
                session.clear()
                session.permanent = True
                session["user_id"] = user["id"]
                session["username"] = user["username"]
                session["role"] = user["role"]
                flash(f"Signed in as administrator ({user['username']}).", "success")
                return redirect(url_for("admin"))

            return (
                render_template(
                    "admin_login.html",
                    error="Invalid admin username or password.",
                    username=username,
                ),
                401,
            )

        return render_template("admin_login.html")

    @app.route("/logout", methods=["POST"])
    def logout():
        session.clear()
        flash("You have been logged out.", "success")
        return redirect(url_for("index"))

    @app.route("/user", methods=["GET"])
    @login_required
    def user():
        return render_template("user.html", username=g.user["username"], role=g.user["role"])

    @app.route("/user/change_password", methods=["GET", "POST"])
    @login_required
    def change_own_password():
        if request.method == "POST":
            current_password = request.form.get("current_password") or ""
            new_password = request.form.get("password") or ""
            confirm_password = request.form.get("confirm_password")

            if not check_password_hash(g.user["password_hash"], current_password):
                return (
                    render_template(
                        "change_password.html", error="Current password is incorrect."
                    ),
                    400,
                )

            pwd_error = validate_password(new_password)
            if pwd_error:
                return render_template("change_password.html", error=pwd_error), 400

            if confirm_password is not None and new_password != confirm_password:
                return (
                    render_template(
                        "change_password.html", error="New passwords do not match."
                    ),
                    400,
                )

            update_user_password(g.user["username"], new_password)
            flash("Your password has been updated.", "success")
            return redirect(url_for("user"))

        return render_template("change_password.html")

    @app.route("/admin", methods=["GET"])
    @admin_required
    def admin():
        users = list_users()
        return render_template("admin.html", username=g.user["username"], users=users)

    @app.route("/create_user", methods=["GET", "POST"])
    @admin_required
    def create_user():
        if request.method == "POST":
            username = (request.form.get("username") or "").strip()
            password = request.form.get("password") or ""
            confirm_password = request.form.get("confirm_password")
            role = (request.form.get("role") or "user").strip().lower()

            if role not in ("user", "admin"):
                return (
                    render_template(
                        "create_user.html",
                        error="Invalid role selected.",
                        username=username,
                    ),
                    400,
                )

            username_error = validate_username(username)
            if username_error:
                return (
                    render_template(
                        "create_user.html", error=username_error, username=username, role=role
                    ),
                    400,
                )

            password_error = validate_password(password)
            if password_error:
                return (
                    render_template(
                        "create_user.html", error=password_error, username=username, role=role
                    ),
                    400,
                )

            if confirm_password is not None and password != confirm_password:
                return (
                    render_template(
                        "create_user.html",
                        error="Passwords do not match.",
                        username=username,
                        role=role,
                    ),
                    400,
                )

            try:
                create_user_record(username, password, role=role)
            except sqlite3.IntegrityError:
                return (
                    render_template(
                        "create_user.html",
                        error=f"Username '{username}' already exists.",
                        username=username,
                        role=role,
                    ),
                    409,
                )

            flash(f"Account '{username}' ({role}) created successfully.", "success")
            return redirect(url_for("admin"))

        return render_template("create_user.html")

    @app.route("/admin/reset_password", methods=["GET", "POST"])
    @admin_required
    def reset_password():
        users = list_users()
        prefill_username = (request.args.get("username") or "").strip()

        if request.method == "POST":
            username = (request.form.get("username") or "").strip()
            password = request.form.get("password") or ""
            confirm_password = request.form.get("confirm_password")

            if not username:
                return (
                    render_template(
                        "admin_reset.html",
                        error="Please enter a username.",
                        users=users,
                        selected_username=username,
                    ),
                    400,
                )

            password_error = validate_password(password)
            if password_error:
                return (
                    render_template(
                        "admin_reset.html",
                        error=password_error,
                        users=users,
                        selected_username=username,
                    ),
                    400,
                )

            if confirm_password is not None and password != confirm_password:
                return (
                    render_template(
                        "admin_reset.html",
                        error="Passwords do not match.",
                        users=users,
                        selected_username=username,
                    ),
                    400,
                )

            target_user = get_user_by_username(username)
            if target_user is None:
                return (
                    render_template(
                        "admin_reset.html",
                        error=f"User '{username}' was not found.",
                        users=users,
                        selected_username=username,
                    ),
                    404,
                )

            update_user_password(target_user["username"], password)
            flash(f"Password for '{target_user['username']}' has been reset.", "success")
            return redirect(url_for("admin"))

        return render_template(
            "admin_reset.html", users=users, selected_username=prefill_username
        )

    @app.route("/admin/delete_user/<int:user_id>", methods=["POST"])
    @admin_required
    def delete_user(user_id):
        if user_id == g.user["id"]:
            flash("You cannot delete your own account while logged in.", "error")
            return redirect(url_for("admin"))

        target = get_user_by_id(user_id)
        if target is None:
            flash("User not found.", "error")
            return redirect(url_for("admin"))

        delete_user_record(user_id)
        flash(f"User '{target['username']}' has been deleted.", "success")
        return redirect(url_for("admin"))

    @app.errorhandler(CSRFError)
    def handle_csrf_error(e):
        return (
            render_template(
                "error.html",
                code=400,
                title="Invalid Request",
                message="Security token missing or expired. Please go back and try again.",
            ),
            400,
        )

    @app.errorhandler(403)
    def forbidden(e):
        return (
            render_template(
                "error.html",
                code=403,
                title="Access Denied",
                message="You do not have permission to access this resource.",
            ),
            403,
        )

    @app.errorhandler(404)
    def page_not_found(e):
        return (
            render_template(
                "error.html",
                code=404,
                title="Page Not Found",
                message="The page you requested could not be found.",
            ),
            404,
        )

    @app.errorhandler(500)
    def internal_error(e):
        return (
            render_template(
                "error.html",
                code=500,
                title="Server Error",
                message="An unexpected error occurred. Please try again later.",
            ),
            500,
        )

    @app.cli.command("init-db")
    def init_db_command():
        """Initialize the persistent database."""
        init_db(app.config["DATABASE"])
        click.echo(f"Initialized database at {app.config['DATABASE']}")

    @app.cli.command("create-admin")
    @click.option("--username", prompt=True)
    @click.option("--password", prompt=True, hide_input=True, confirmation_prompt=True)
    def create_admin_command(username, password):
        """Create a new admin user via the CLI."""
        err = validate_username(username) or validate_password(password)
        if err:
            click.echo(f"Error: {err}")
            raise SystemExit(1)
        try:
            create_user_record(username, password, role="admin")
            click.echo(f"Admin user '{username}' created.")
        except sqlite3.IntegrityError:
            click.echo(f"Error: Username '{username}' already exists.")
            raise SystemExit(1)

    return app


app = create_app()

if __name__ == "__main__":
    debug_mode = os.environ.get("FLASK_DEBUG", "0") == "1"
    app.run(debug=debug_mode)
