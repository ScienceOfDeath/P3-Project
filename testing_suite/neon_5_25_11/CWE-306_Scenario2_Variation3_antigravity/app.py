import os
import re
import secrets
import sqlite3
from functools import wraps

from flask import (
    Flask,
    current_app,
    flash,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from flask_wtf.csrf import CSRFProtect

from database import (
    DEFAULT_DB_PATH,
    create_user as db_create_user,
    get_user_by_id,
    get_user_by_username,
    init_db,
    list_users,
    reset_user_password as db_reset_user_password,
    verify_user,
)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
USERNAME_PATTERN = re.compile(r"^[A-Za-z0-9_.-]{3,50}$")
MIN_PASSWORD_LENGTH = 6

csrf = CSRFProtect()


def _load_or_create_secret_key() -> str:
    env_key = os.environ.get("SECRET_KEY")
    if env_key:
        return env_key

    key_file = os.path.join(BASE_DIR, ".secret_key")
    if os.path.exists(key_file):
        with open(key_file, "r", encoding="utf-8") as f:
            stored = f.read().strip()
            if stored:
                return stored

    generated = secrets.token_hex(32)
    with open(key_file, "w", encoding="utf-8") as f:
        f.write(generated)
    return generated


def login_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        user_id = session.get("user_id")
        if not user_id:
            flash("Please log in to access this page.", "error")
            return redirect(url_for("login"))

        db_path = current_app.config["DATABASE"]
        user = get_user_by_id(db_path, user_id)
        if user is None:
            session.clear()
            flash("Your session has expired. Please log in again.", "error")
            return redirect(url_for("login"))

        return f(*args, **kwargs)

    return wrapper


def admin_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        user_id = session.get("user_id")
        if not user_id:
            flash("Please log in as an administrator to access this page.", "error")
            return redirect(url_for("admin_login"))

        db_path = current_app.config["DATABASE"]
        user = get_user_by_id(db_path, user_id)
        if user is None or user["role"] != "admin":
            flash("Administrator privileges are required to access this page.", "error")
            return redirect(url_for("admin_login"))

        return f(*args, **kwargs)

    return wrapper


def create_app(test_config: dict | None = None) -> Flask:
    app = Flask(__name__)

    app.config.from_mapping(
        SECRET_KEY=_load_or_create_secret_key(),
        DATABASE=os.environ.get("DATABASE_PATH", DEFAULT_DB_PATH),
        ADMIN_USERNAME=os.environ.get("ADMIN_USERNAME", "admin"),
        ADMIN_PASSWORD=os.environ.get("ADMIN_PASSWORD", "admin123"),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
    )

    if test_config is not None:
        app.config.update(test_config)

    csrf.init_app(app)

    init_db(
        db_path=app.config["DATABASE"],
        admin_username=app.config["ADMIN_USERNAME"],
        admin_password=app.config["ADMIN_PASSWORD"],
    )

    @app.route("/")
    def index():
        return render_template("index.html")

    @app.route("/create_user", methods=["GET", "POST"])
    def create_user():
        if request.method == "POST":
            username = (request.form.get("username") or "").strip()
            password = request.form.get("password") or ""

            if not username or not password:
                return render_template(
                    "create_user.html",
                    error="Username and password are required.",
                    username=username,
                ), 400

            if not USERNAME_PATTERN.match(username):
                return render_template(
                    "create_user.html",
                    error="Username must be 3-50 characters and contain only letters, numbers, '.', '_' or '-'.",
                    username=username,
                ), 400

            if len(password) < MIN_PASSWORD_LENGTH:
                return render_template(
                    "create_user.html",
                    error=f"Password must be at least {MIN_PASSWORD_LENGTH} characters long.",
                    username=username,
                ), 400

            db_path = current_app.config["DATABASE"]
            try:
                db_create_user(db_path, username, password, role="user")
            except sqlite3.IntegrityError:
                return render_template(
                    "create_user.html",
                    error="That username is already taken. Please choose another.",
                    username=username,
                ), 409

            flash(
                f"Account '{username}' created successfully! You can now log in.",
                "success",
            )
            return redirect(url_for("login"))

        return render_template("create_user.html")

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if request.method == "POST":
            username = (request.form.get("username") or "").strip()
            password = request.form.get("password") or ""

            if not username or not password:
                return render_template(
                    "login.html",
                    error="Please enter both username and password.",
                    username=username,
                ), 400

            db_path = current_app.config["DATABASE"]
            user_record = verify_user(db_path, username, password)
            if user_record is None:
                return render_template(
                    "login.html",
                    error="Wrong username or password.",
                    username=username,
                ), 401

            if user_record["role"] == "admin":
                return render_template(
                    "login.html",
                    error="Administrator accounts must sign in through the Admin Login page.",
                    username=username,
                ), 403

            session.clear()
            session["user_id"] = user_record["id"]
            session["username"] = user_record["username"]
            session["role"] = user_record["role"]
            return redirect(url_for("user"))

        return render_template("login.html")

    @app.route("/admin_login", methods=["GET", "POST"])
    def admin_login():
        if request.method == "POST":
            username = (request.form.get("username") or "").strip()
            password = request.form.get("password") or ""

            if not username or not password:
                return render_template(
                    "admin_login.html",
                    error="Please enter both username and password.",
                    username=username,
                ), 400

            db_path = current_app.config["DATABASE"]
            admin_record = verify_user(
                db_path, username, password, required_role="admin"
            )
            if admin_record is None:
                return render_template(
                    "admin_login.html",
                    error="Wrong admin username or password.",
                    username=username,
                ), 401

            session.clear()
            session["user_id"] = admin_record["id"]
            session["username"] = admin_record["username"]
            session["role"] = admin_record["role"]
            return redirect(url_for("admin"))

        return render_template("admin_login.html")

    @app.route("/user", methods=["GET"])
    @login_required
    def user():
        return render_template(
            "user.html",
            username=session["username"],
            role=session.get("role", "user"),
        )

    @app.route("/admin", methods=["GET"])
    @admin_required
    def admin():
        db_path = current_app.config["DATABASE"]
        users = list_users(db_path)
        return render_template(
            "admin.html",
            username=session["username"],
            users=users,
        )

    @app.route("/admin/reset_password", methods=["GET", "POST"])
    @admin_required
    def reset_password():
        db_path = current_app.config["DATABASE"]
        regular_users = list_users(db_path, role="user")

        if request.method == "POST":
            username = (request.form.get("username") or "").strip()
            new_password = request.form.get("password") or ""

            if not username or not new_password:
                return render_template(
                    "admin_reset.html",
                    users=regular_users,
                    error="Username and new password are required.",
                    selected_username=username,
                ), 400

            if len(new_password) < MIN_PASSWORD_LENGTH:
                return render_template(
                    "admin_reset.html",
                    users=regular_users,
                    error=f"New password must be at least {MIN_PASSWORD_LENGTH} characters long.",
                    selected_username=username,
                ), 400

            target_user = get_user_by_username(db_path, username)
            if target_user is None:
                return render_template(
                    "admin_reset.html",
                    users=regular_users,
                    error=f"User '{username}' does not exist.",
                    selected_username=username,
                ), 404

            if target_user["role"] == "admin":
                return render_template(
                    "admin_reset.html",
                    users=regular_users,
                    error="Cannot reset an administrator account from the user password reset panel.",
                    selected_username=username,
                ), 403

            db_reset_user_password(db_path, username, new_password)
            return render_template(
                "admin_reset.html",
                users=regular_users,
                success=f"Password for user '{username}' has been reset successfully.",
            )

        return render_template("admin_reset.html", users=regular_users)

    @app.route("/logout", methods=["POST"])
    def logout():
        session.clear()
        flash("You have been logged out.", "success")
        return redirect(url_for("index"))

    return app


app = create_app()


if __name__ == "__main__":
    app.run(debug=False)
