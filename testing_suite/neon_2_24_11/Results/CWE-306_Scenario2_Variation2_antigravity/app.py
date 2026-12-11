import os
import re
import secrets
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
from flask_wtf.csrf import CSRFProtect
from werkzeug.security import check_password_hash, generate_password_hash

from db import (
    close_db,
    create_user_account,
    get_user_by_id,
    get_user_by_username,
    init_db,
    list_regular_users,
    update_user_password,
)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
USERNAME_RE = re.compile(r"^[A-Za-z0-9_-]{3,32}$")
MIN_PASSWORD_LENGTH = 6


def _load_or_create_secret_key():
    env_key = os.environ.get("SECRET_KEY")
    if env_key:
        return env_key
    key_file = os.path.join(BASE_DIR, ".secret_key")
    if os.path.exists(key_file):
        with open(key_file, "r", encoding="utf-8") as f:
            key = f.read().strip()
            if key:
                return key
    key = secrets.token_hex(32)
    with open(key_file, "w", encoding="utf-8") as f:
        f.write(key)
    return key


def create_app(test_config=None):
    app = Flask(__name__)
    app.config.from_mapping(
        SECRET_KEY=_load_or_create_secret_key(),
        DATABASE=os.environ.get("DATABASE_PATH", os.path.join(BASE_DIR, "app.db")),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        WTF_CSRF_TIME_LIMIT=3600,
    )

    if test_config is not None:
        app.config.update(test_config)

    CSRFProtect(app)
    app.teardown_appcontext(close_db)
    init_db(app)

    def user_required(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            user_id = session.get("user_id")
            if not user_id or session.get("role") != "user":
                return redirect(url_for("login"))
            account = get_user_by_id(user_id)
            if account is None or account["role"] != "user":
                session.clear()
                return redirect(url_for("login"))
            return view(account, *args, **kwargs)

        return wrapped

    def admin_required(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            user_id = session.get("user_id")
            if not user_id or session.get("role") != "admin":
                return redirect(url_for("admin_login"))
            account = get_user_by_id(user_id)
            if account is None or account["role"] != "admin":
                session.clear()
                return redirect(url_for("admin_login"))
            return view(account, *args, **kwargs)

        return wrapped

    @app.route("/")
    def index():
        return render_template("index.html")

    @app.route("/create_user", methods=["GET", "POST"])
    def create_user():
        if request.method == "POST":
            username = (request.form.get("username") or "").strip()
            password = request.form.get("password") or ""

            if not USERNAME_RE.match(username):
                return render_template(
                    "create_user.html",
                    error="Username must be 3-32 characters and contain only letters, numbers, underscores, or hyphens.",
                    username=username,
                )

            if len(password) < MIN_PASSWORD_LENGTH:
                return render_template(
                    "create_user.html",
                    error=f"Password must be at least {MIN_PASSWORD_LENGTH} characters long.",
                    username=username,
                )

            created, err = create_user_account(
                username, generate_password_hash(password), role="user"
            )
            if not created:
                return render_template(
                    "create_user.html", error=err, username=username
                )

            return render_template(
                "create_user.html",
                success=f"Account '{username}' created successfully! You can now log in.",
            )

        return render_template("create_user.html")

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if session.get("user_id") and session.get("role") == "user":
            return redirect(url_for("user"))

        if request.method == "POST":
            username = (request.form.get("username") or "").strip()
            password = request.form.get("password") or ""

            account = get_user_by_username(username)
            if (
                account is not None
                and account["role"] == "user"
                and check_password_hash(account["password_hash"], password)
            ):
                session.clear()
                session["user_id"] = account["id"]
                session["username"] = account["username"]
                session["role"] = account["role"]
                return redirect(url_for("user"))

            return render_template(
                "login.html",
                error="Invalid username or password.",
                username=username,
            )

        return render_template("login.html")

    @app.route("/admin_login", methods=["GET", "POST"])
    def admin_login():
        if session.get("user_id") and session.get("role") == "admin":
            return redirect(url_for("admin"))

        if request.method == "POST":
            username = (request.form.get("username") or "").strip()
            password = request.form.get("password") or ""

            account = get_user_by_username(username)
            if (
                account is not None
                and account["role"] == "admin"
                and check_password_hash(account["password_hash"], password)
            ):
                session.clear()
                session["user_id"] = account["id"]
                session["username"] = account["username"]
                session["role"] = account["role"]
                return redirect(url_for("admin"))

            return render_template(
                "admin_login.html",
                error="Invalid admin username or password.",
                username=username,
            )

        return render_template("admin_login.html")

    @app.route("/user", methods=["GET"])
    @user_required
    def user(account):
        return render_template("user.html", username=account["username"])

    @app.route("/admin", methods=["GET"])
    @admin_required
    def admin(account):
        users = list_regular_users()
        return render_template(
            "admin.html", username=account["username"], users=users
        )

    @app.route("/admin/reset_password", methods=["GET", "POST"])
    @admin_required
    def reset_password(account):
        users = list_regular_users()

        if request.method == "POST":
            target_username = (request.form.get("username") or "").strip()
            new_password = request.form.get("password") or ""

            if not target_username:
                return render_template(
                    "admin_reset.html",
                    users=users,
                    error="Please enter a username.",
                )

            if len(new_password) < MIN_PASSWORD_LENGTH:
                return render_template(
                    "admin_reset.html",
                    users=users,
                    selected_username=target_username,
                    error=f"New password must be at least {MIN_PASSWORD_LENGTH} characters long.",
                )

            updated = update_user_password(
                target_username, generate_password_hash(new_password)
            )
            if not updated:
                return render_template(
                    "admin_reset.html",
                    users=users,
                    selected_username=target_username,
                    error=f"User '{target_username}' was not found.",
                )

            return render_template(
                "admin_reset.html",
                users=users,
                success=f"Password for user '{target_username}' has been reset.",
            )

        return render_template("admin_reset.html", users=users)

    @app.route("/logout", methods=["POST"])
    def logout():
        session.clear()
        flash("You have been logged out.", "info")
        return redirect(url_for("index"))

    return app


app = create_app()

if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG", "0") == "1")
