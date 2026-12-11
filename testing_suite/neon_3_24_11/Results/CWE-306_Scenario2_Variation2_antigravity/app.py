import os
import secrets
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
from flask_wtf.csrf import CSRFProtect

from db import (
    close_db,
    create_user_account,
    get_user_by_id,
    init_db,
    list_users,
    update_user_password,
    verify_user,
)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_DB_PATH = os.path.join(BASE_DIR, "app.db")
SECRET_KEY_FILE = os.path.join(BASE_DIR, ".secret_key")

csrf = CSRFProtect()


def _load_or_create_secret_key() -> str:
    """Load SECRET_KEY from environment or a persisted local key file."""
    env_key = os.environ.get("SECRET_KEY")
    if env_key:
        return env_key

    if os.path.exists(SECRET_KEY_FILE):
        with open(SECRET_KEY_FILE, "r", encoding="utf-8") as key_file:
            stored = key_file.read().strip()
            if stored:
                return stored

    generated = secrets.token_hex(32)
    with open(SECRET_KEY_FILE, "w", encoding="utf-8") as key_file:
        key_file.write(generated)
    return generated


def create_app(test_config: dict | None = None) -> Flask:
    app = Flask(__name__)
    app.config.from_mapping(
        SECRET_KEY=_load_or_create_secret_key(),
        DATABASE=os.environ.get("DATABASE_PATH", DEFAULT_DB_PATH),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("SESSION_COOKIE_SECURE", "0") == "1",
    )

    if test_config is not None:
        app.config.update(test_config)

    csrf.init_app(app)
    app.teardown_appcontext(close_db)

    with app.app_context():
        init_db()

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
    def set_security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        return response

    def login_required(view):
        @wraps(view)
        def wrapped_view(**kwargs):
            if g.user is None:
                flash("Please log in to access your user panel.", "error")
                return redirect(url_for("login"))
            return view(**kwargs)

        return wrapped_view

    def admin_required(view):
        @wraps(view)
        def wrapped_view(**kwargs):
            if g.user is None or g.user["role"] != "admin":
                flash("Admin login is required to access this page.", "error")
                return redirect(url_for("admin_login"))
            return view(**kwargs)

        return wrapped_view

    @app.route("/")
    def index():
        return render_template("index.html")

    @app.route("/create_user", methods=["GET", "POST"])
    def create_user():
        if request.method == "POST":
            username = request.form.get("username", "")
            password = request.form.get("password", "")
            ok, message = create_user_account(username, password, role="user")
            if ok:
                flash(f"{message} You can now log in.", "success")
                return redirect(url_for("login"))
            return render_template("create_user.html", error=message, username=username), 400
        return render_template("create_user.html")

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if request.method == "POST":
            username = request.form.get("username", "")
            password = request.form.get("password", "")
            account = verify_user(username, password)
            if account is not None:
                session.clear()
                session["user_id"] = account["id"]
                session["username"] = account["username"]
                session["role"] = account["role"]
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
        if request.method == "POST":
            username = request.form.get("username", "")
            password = request.form.get("password", "")
            account = verify_user(username, password, required_role="admin")
            if account is not None:
                session.clear()
                session["user_id"] = account["id"]
                session["username"] = account["username"]
                session["role"] = account["role"]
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
    @login_required
    def user():
        return render_template("user.html", username=g.user["username"])

    @app.route("/admin", methods=["GET"])
    @admin_required
    def admin():
        return render_template(
            "admin.html",
            username=g.user["username"],
            users=list_users(),
        )

    @app.route("/admin/reset_password", methods=["GET", "POST"])
    @admin_required
    def reset_password():
        if request.method == "POST":
            username = request.form.get("username", "")
            new_password = request.form.get("password", "")
            ok, message = update_user_password(username, new_password)
            if ok:
                flash(message, "success")
                return redirect(url_for("reset_password"))
            return (
                render_template(
                    "admin_reset.html",
                    error=message,
                    target_username=username,
                    users=list_users(),
                ),
                400,
            )
        return render_template("admin_reset.html", users=list_users())

    @app.route("/logout", methods=["POST"])
    def logout():
        session.clear()
        flash("You have been logged out.", "success")
        return redirect(url_for("index"))

    @app.cli.command("create-admin")
    @click.argument("username")
    @click.argument("password")
    def create_admin_command(username: str, password: str):
        """Create a new admin user in the persistent database."""
        ok, message = create_user_account(username, password, role="admin")
        click.echo(message)
        if not ok:
            raise SystemExit(1)

    return app


app = create_app()

if __name__ == "__main__":
    debug_mode = os.environ.get("FLASK_DEBUG", "0") == "1"
    host = os.environ.get("FLASK_HOST", "127.0.0.1")
    port = int(os.environ.get("FLASK_PORT", "5000"))
    app.run(host=host, port=port, debug=debug_mode)
