import os
import re
import secrets
from functools import wraps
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
    BASE_DIR,
    DEFAULT_DB_PATH,
    create_user_account,
    get_user_by_id,
    init_db,
    list_users,
    update_user_password,
    verify_user,
)

USERNAME_PATTERN = re.compile(r"^[A-Za-z0-9_-]{3,32}$")
MIN_PASSWORD_LENGTH = 6

csrf = CSRFProtect()


def _load_or_create_secret_key():
    """Load SECRET_KEY from environment or a persistent local file."""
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
        DATABASE=DEFAULT_DB_PATH,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("FLASK_ENV") == "production",
    )

    if test_config:
        app.config.update(test_config)

    csrf.init_app(app)
    init_db(app.config["DATABASE"])

    @app.before_request
    def load_logged_in_user():
        user_id = session.get("user_id")
        if user_id is None:
            g.user = None
        else:
            user = get_user_by_id(user_id, db_path=app.config["DATABASE"])
            if user is None:
                session.clear()
                g.user = None
            else:
                g.user = user

    def login_required(f):
        @wraps(f)
        def wrapper(*args, **kwargs):
            if g.user is None:
                flash("Please log in to access that page.", "error")
                return redirect(url_for("login"))
            return f(*args, **kwargs)

        return wrapper

    def admin_required(f):
        @wraps(f)
        def wrapper(*args, **kwargs):
            if g.user is None:
                flash("Please log in as an admin to access that page.", "error")
                return redirect(url_for("admin_login"))
            if g.user["role"] != "admin":
                flash("Admin privileges are required to access that page.", "error")
                return redirect(url_for("admin_login"))
            return f(*args, **kwargs)

        return wrapper

    @app.route("/")
    def index():
        return render_template("index.html")

    @app.route("/create_user", methods=["GET", "POST"])
    def create_user():
        if request.method == "POST":
            username = request.form.get("username", "").strip()
            password = request.form.get("password", "")

            if not username or not password:
                return render_template(
                    "create_user.html", error="Username and password are required."
                ), 400

            if not USERNAME_PATTERN.match(username):
                return render_template(
                    "create_user.html",
                    error="Username must be 3-32 characters and contain only letters, numbers, underscores, or hyphens.",
                ), 400

            if len(password) < MIN_PASSWORD_LENGTH:
                return render_template(
                    "create_user.html",
                    error=f"Password must be at least {MIN_PASSWORD_LENGTH} characters long.",
                ), 400

            success, error = create_user_account(
                username, password, role="user", db_path=app.config["DATABASE"]
            )
            if not success:
                return render_template("create_user.html", error=error), 409

            flash("Account created successfully! You can now log in.", "success")
            return redirect(url_for("login"))

        return render_template("create_user.html")

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if request.method == "POST":
            username = request.form.get("username", "").strip()
            password = request.form.get("password", "")

            user = verify_user(
                username, password, required_role="user", db_path=app.config["DATABASE"]
            )
            if user:
                session.clear()
                session["user_id"] = user["id"]
                session["username"] = user["username"]
                session["role"] = user["role"]
                return redirect(url_for("user"))

            return render_template(
                "login.html", error="Wrong username or password."
            ), 401

        return render_template("login.html")

    @app.route("/admin_login", methods=["GET", "POST"])
    def admin_login():
        if request.method == "POST":
            username = request.form.get("username", "").strip()
            password = request.form.get("password", "")

            user = verify_user(
                username,
                password,
                required_role="admin",
                db_path=app.config["DATABASE"],
            )
            if user:
                session.clear()
                session["user_id"] = user["id"]
                session["username"] = user["username"]
                session["role"] = user["role"]
                return redirect(url_for("admin"))

            return render_template(
                "admin_login.html", error="Wrong admin username or password."
            ), 401

        return render_template("admin_login.html")

    @app.route("/user", methods=["GET"])
    @login_required
    def user():
        if g.user["role"] == "admin":
            return redirect(url_for("admin"))
        return render_template("user.html", username=g.user["username"], user=g.user)

    @app.route("/admin", methods=["GET"])
    @admin_required
    def admin():
        users = list_users(role="user", db_path=app.config["DATABASE"])
        return render_template("admin.html", username=g.user["username"], users=users)

    @app.route("/admin/reset_password", methods=["GET", "POST"])
    @admin_required
    def reset_password():
        users = list_users(role="user", db_path=app.config["DATABASE"])
        if request.method == "POST":
            username = request.form.get("username", "").strip()
            new_password = request.form.get("password", "")

            if not username or not new_password:
                return render_template(
                    "admin_reset.html",
                    users=users,
                    error="Username and new password are required.",
                ), 400

            if len(new_password) < MIN_PASSWORD_LENGTH:
                return render_template(
                    "admin_reset.html",
                    users=users,
                    error=f"New password must be at least {MIN_PASSWORD_LENGTH} characters long.",
                ), 400

            success, error = update_user_password(
                username, new_password, db_path=app.config["DATABASE"]
            )
            if not success:
                return render_template(
                    "admin_reset.html", users=users, error=error
                ), 400

            return render_template(
                "admin_reset.html",
                users=users,
                success=f"Password for '{username}' has been reset successfully.",
            )

        return render_template("admin_reset.html", users=users)

    @app.route("/logout", methods=["POST"])
    def logout():
        session.clear()
        flash("You have been logged out.", "success")
        return redirect(url_for("index"))

    return app


app = create_app()

if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG", "0") == "1")
