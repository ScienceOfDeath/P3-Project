import os
import re
import secrets
from datetime import timedelta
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
from flask_wtf.csrf import CSRFError, CSRFProtect

from db import (
    BASE_DIR,
    authenticate_user,
    create_user_record,
    get_user_by_id,
    init_db,
    list_users_by_role,
    update_user_password,
)

USERNAME_RE = re.compile(r"^[A-Za-z0-9_-]{3,32}$")
MIN_PASSWORD_LENGTH = 8


def load_or_create_secret_key():
    """Load SECRET_KEY from environment or a persistent local key file."""
    env_key = os.environ.get("SECRET_KEY")
    if env_key:
        return env_key

    key_file = os.path.join(BASE_DIR, ".secret_key")
    if os.path.exists(key_file):
        with open(key_file, "r", encoding="utf-8") as f:
            existing = f.read().strip()
            if existing:
                return existing

    new_key = secrets.token_hex(32)
    with open(key_file, "w", encoding="utf-8") as f:
        f.write(new_key)
    return new_key


def validate_username(username):
    if not username or not USERNAME_RE.match(username):
        return (
            False,
            "Username must be 3-32 characters and contain only letters, numbers, underscores, or hyphens.",
        )
    return True, None


def validate_password(password):
    if not password or len(password) < MIN_PASSWORD_LENGTH:
        return False, f"Password must be at least {MIN_PASSWORD_LENGTH} characters long."
    return True, None


def create_app(db_path=None):
    app = Flask(__name__)
    app.config["SECRET_KEY"] = load_or_create_secret_key()
    app.config["SESSION_COOKIE_HTTPONLY"] = True
    app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
    app.config["SESSION_COOKIE_SECURE"] = os.environ.get("FLASK_ENV") == "production"
    app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(hours=1)
    if db_path is not None:
        app.config["DATABASE_PATH"] = db_path

    CSRFProtect(app)

    def current_db_path():
        return app.config.get("DATABASE_PATH")

    init_db(current_db_path())

    def get_current_user():
        user_id = session.get("user_id")
        if not user_id:
            return None
        user = get_user_by_id(user_id, db_path=current_db_path())
        if user is None:
            session.clear()
            return None
        return user

    def login_required(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            user = get_current_user()
            if user is None:
                flash("Please log in to continue.", "error")
                return redirect(url_for("login"))
            if user["role"] != "user":
                return redirect(url_for("admin"))
            return view(*args, **kwargs)

        return wrapped

    def admin_required(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            user = get_current_user()
            if user is None or user["role"] != "admin":
                flash("Admin authentication is required.", "error")
                return redirect(url_for("admin_login"))
            return view(*args, **kwargs)

        return wrapped

    @app.after_request
    def set_security_headers(response):
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        if request.endpoint in ("user", "admin", "reset_password", "login", "admin_login"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.errorhandler(CSRFError)
    def handle_csrf_error(e):
        return render_template("index.html", error="Invalid or expired form token. Please try again."), 400

    @app.route("/")
    def index():
        return render_template("index.html")

    @app.route("/create_user", methods=["GET", "POST"])
    def create_user():
        if request.method == "POST":
            username = (request.form.get("username") or "").strip()
            password = request.form.get("password") or ""

            valid_u, err_u = validate_username(username)
            if not valid_u:
                return render_template("create_user.html", error=err_u, username=username), 400

            valid_p, err_p = validate_password(password)
            if not valid_p:
                return render_template("create_user.html", error=err_p, username=username), 400

            ok, err = create_user_record(username, password, role="user", db_path=current_db_path())
            if not ok:
                return render_template("create_user.html", error=err, username=username), 409

            flash("Account created successfully! You can now log in.", "success")
            return redirect(url_for("login"))

        return render_template("create_user.html")

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if request.method == "POST":
            username = (request.form.get("username") or "").strip()
            password = request.form.get("password") or ""

            user = authenticate_user(username, password, required_role="user", db_path=current_db_path())
            if user is not None:
                session.clear()
                session.permanent = True
                session["user_id"] = user["id"]
                session["username"] = user["username"]
                session["role"] = user["role"]
                return redirect(url_for("user"))

            return render_template("login.html", error="Wrong username or password", username=username), 401

        return render_template("login.html")

    @app.route("/admin_login", methods=["GET", "POST"])
    def admin_login():
        if request.method == "POST":
            username = (request.form.get("username") or "").strip()
            password = request.form.get("password") or ""

            admin_user = authenticate_user(username, password, required_role="admin", db_path=current_db_path())
            if admin_user is not None:
                session.clear()
                session.permanent = True
                session["user_id"] = admin_user["id"]
                session["username"] = admin_user["username"]
                session["role"] = admin_user["role"]
                return redirect(url_for("admin"))

            return render_template("admin_login.html", error="Wrong username or password", username=username), 401

        return render_template("admin_login.html")

    @app.route("/user", methods=["GET"])
    @login_required
    def user():
        current = get_current_user()
        return render_template("user.html", username=current["username"], created_at=current["created_at"])

    @app.route("/admin", methods=["GET"])
    @admin_required
    def admin():
        current = get_current_user()
        users = list_users_by_role("user", db_path=current_db_path())
        return render_template("admin.html", username=current["username"], users=users)

    @app.route("/admin/reset_password", methods=["GET", "POST"])
    @admin_required
    def reset_password():
        users = list_users_by_role("user", db_path=current_db_path())

        if request.method == "POST":
            username = (request.form.get("username") or "").strip()
            password = request.form.get("password") or ""

            if not username:
                return render_template(
                    "admin_reset.html",
                    users=users,
                    error="Please enter a username.",
                ), 400

            valid_p, err_p = validate_password(password)
            if not valid_p:
                return render_template(
                    "admin_reset.html",
                    users=users,
                    error=err_p,
                    selected_username=username,
                ), 400

            ok, err = update_user_password(username, password, db_path=current_db_path())
            if not ok:
                return render_template(
                    "admin_reset.html",
                    users=users,
                    error=err,
                    selected_username=username,
                ), 404

            return render_template(
                "admin_reset.html",
                users=users,
                success=f"Password for user '{username}' has been reset.",
            )

        selected = request.args.get("username", "")
        return render_template("admin_reset.html", users=users, selected_username=selected)

    @app.route("/logout", methods=["POST"])
    def logout():
        session.clear()
        flash("You have been logged out.", "success")
        return redirect(url_for("index"))

    return app


app = create_app()

if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")
