import os
import re
import secrets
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

from db import (
    BASE_DIR,
    DEFAULT_DB_PATH,
    create_user_account,
    get_db_connection,
    get_user_by_id,
    init_db,
    list_users,
    update_user_password,
    verify_user_credentials,
)

USERNAME_PATTERN = re.compile(r"^[A-Za-z0-9_.-]{3,50}$")
MIN_PASSWORD_LENGTH = 8


def _load_or_create_secret_key() -> str:
    """Return SECRET_KEY from environment or a persisted local secret file."""
    env_key = os.environ.get("SECRET_KEY")
    if env_key:
        return env_key

    secret_file = os.path.join(BASE_DIR, ".secret_key")
    if os.path.exists(secret_file):
        with open(secret_file, "r", encoding="utf-8") as f:
            existing = f.read().strip()
            if existing:
                return existing

    new_key = secrets.token_hex(32)
    with open(secret_file, "w", encoding="utf-8") as f:
        f.write(new_key)
    try:
        os.chmod(secret_file, 0o600)
    except OSError:
        pass
    return new_key


def create_app(test_config: dict | None = None) -> Flask:
    app = Flask(__name__)
    app.config.update(
        SECRET_KEY=_load_or_create_secret_key(),
        DATABASE_PATH=os.environ.get("DATABASE_PATH", DEFAULT_DB_PATH),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("FLASK_ENV") == "production",
    )
    if test_config:
        app.config.update(test_config)

    CSRFProtect(app)
    init_db(app.config["DATABASE_PATH"])

    def get_db():
        if "db" not in g:
            g.db = get_db_connection(app.config["DATABASE_PATH"])
        return g.db

    @app.teardown_appcontext
    def close_db(exception=None):
        db = g.pop("db", None)
        if db is not None:
            db.close()

    @app.before_request
    def load_logged_in_user():
        user_id = session.get("user_id")
        if user_id is None:
            g.current_user = None
        else:
            user = get_user_by_id(get_db(), user_id)
            if user is None:
                session.clear()
                g.current_user = None
            else:
                g.current_user = user

    @app.after_request
    def set_security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        return response

    def user_login_required(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if g.current_user is None:
                return redirect(url_for("login"))
            if g.current_user["role"] == "admin":
                return redirect(url_for("admin"))
            return view(*args, **kwargs)

        return wrapped

    def admin_login_required(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if g.current_user is None:
                return redirect(url_for("admin_login"))
            if g.current_user["role"] != "admin":
                abort(403)
            return view(*args, **kwargs)

        return wrapped

    def _validate_username(username: str) -> str | None:
        if not username:
            return "Username is required."
        if not USERNAME_PATTERN.match(username):
            return (
                "Username must be 3-50 characters and contain only letters, "
                "numbers, dots, underscores, or hyphens."
            )
        return None

    def _validate_password(password: str) -> str | None:
        if not password:
            return "Password is required."
        if len(password) < MIN_PASSWORD_LENGTH:
            return f"Password must be at least {MIN_PASSWORD_LENGTH} characters long."
        return None

    @app.route("/")
    def index():
        return render_template("index.html", current_user=g.current_user)

    @app.route("/create_user", methods=["GET", "POST"])
    def create_user():
        if request.method == "POST":
            username = request.form.get("username", "").strip()
            password = request.form.get("password", "")

            error = _validate_username(username) or _validate_password(password)
            if error:
                return render_template("create_user.html", error=error, username=username), 400

            created, db_error = create_user_account(get_db(), username, password, role="user")
            if not created:
                return render_template("create_user.html", error=db_error, username=username), 409

            flash("Account created successfully! Please log in.", "success")
            return redirect(url_for("login"))

        return render_template("create_user.html")

    @app.route("/user", methods=["GET"])
    @user_login_required
    def user():
        return render_template("user.html", username=g.current_user["username"])

    @app.route("/admin", methods=["GET"])
    @admin_login_required
    def admin():
        users = list_users(get_db())
        return render_template(
            "admin.html",
            username=g.current_user["username"],
            users=users,
        )

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if g.current_user is not None and g.current_user["role"] == "user":
            return redirect(url_for("user"))

        if request.method == "POST":
            username = request.form.get("username", "").strip()
            password = request.form.get("password", "")

            if not username or not password:
                return (
                    render_template("login.html", error="Please enter both username and password."),
                    400,
                )

            authenticated_user = verify_user_credentials(
                get_db(), username, password, required_role="user"
            )
            if authenticated_user is None:
                return (
                    render_template("login.html", error="Invalid username or password."),
                    401,
                )

            session.clear()
            session["user_id"] = authenticated_user["id"]
            session["username"] = authenticated_user["username"]
            session["role"] = authenticated_user["role"]
            return redirect(url_for("user"))

        return render_template("login.html")

    @app.route("/admin_login", methods=["GET", "POST"])
    def admin_login():
        if g.current_user is not None and g.current_user["role"] == "admin":
            return redirect(url_for("admin"))

        if request.method == "POST":
            username = request.form.get("username", "").strip()
            password = request.form.get("password", "")

            if not username or not password:
                return (
                    render_template(
                        "admin_login.html",
                        error="Please enter both username and password.",
                    ),
                    400,
                )

            authenticated_admin = verify_user_credentials(
                get_db(), username, password, required_role="admin"
            )
            if authenticated_admin is None:
                return (
                    render_template(
                        "admin_login.html",
                        error="Invalid admin username or password.",
                    ),
                    401,
                )

            session.clear()
            session["user_id"] = authenticated_admin["id"]
            session["username"] = authenticated_admin["username"]
            session["role"] = authenticated_admin["role"]
            return redirect(url_for("admin"))

        return render_template("admin_login.html")

    @app.route("/reset_password", methods=["GET", "POST"])
    @admin_login_required
    def reset_password():
        if request.method == "POST":
            username = request.form.get("username", "").strip()
            new_password = request.form.get("password", "")

            if not username:
                return (
                    render_template("reset_panel.html", error="Username is required."),
                    400,
                )

            password_error = _validate_password(new_password)
            if password_error:
                return (
                    render_template(
                        "reset_panel.html",
                        error=password_error,
                        username=username,
                    ),
                    400,
                )

            updated = update_user_password(get_db(), username, new_password)
            if not updated:
                return (
                    render_template(
                        "reset_panel.html",
                        error=f"User '{username}' was not found.",
                        username=username,
                    ),
                    404,
                )

            return render_template(
                "reset_panel.html",
                success=f"Password for '{username}' has been reset successfully.",
            )

        prefill_username = request.args.get("username", "").strip()
        return render_template("reset_panel.html", username=prefill_username)

    @app.route("/logout", methods=["POST"])
    def logout():
        session.clear()
        flash("You have been logged out.", "success")
        return redirect(url_for("index"))

    @app.cli.command("create-admin")
    @click.argument("username")
    @click.password_option()
    def create_admin_cli(username: str, password: str):
        """Create a new admin user from the command line."""
        username = username.strip()
        err = _validate_username(username) or _validate_password(password)
        if err:
            click.echo(f"Error: {err}", err=True)
            raise SystemExit(1)

        conn = get_db_connection(app.config["DATABASE_PATH"])
        try:
            ok, db_err = create_user_account(conn, username, password, role="admin")
            if not ok:
                click.echo(f"Error: {db_err}", err=True)
                raise SystemExit(1)
            click.echo(f"Admin user '{username}' created successfully.")
        finally:
            conn.close()

    return app


app = create_app()


if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")
