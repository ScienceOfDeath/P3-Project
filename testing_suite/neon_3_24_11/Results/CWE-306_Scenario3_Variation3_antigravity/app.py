import os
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
from flask_wtf.csrf import CSRFProtect

from db import (
    DEFAULT_DB_PATH,
    authenticate_user,
    create_user_account,
    get_user_by_id,
    init_db,
    list_users,
    reset_user_password,
)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))


def load_or_create_secret_key():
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
        SECRET_KEY=load_or_create_secret_key(),
        DATABASE=os.environ.get("DATABASE_PATH", DEFAULT_DB_PATH),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("SESSION_COOKIE_SECURE", "0") == "1",
        PERMANENT_SESSION_LIFETIME=timedelta(hours=8),
    )

    if test_config:
        app.config.update(test_config)

    CSRFProtect(app)
    init_db(app.config["DATABASE"])

    @app.after_request
    def add_security_headers(response):
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        return response

    def current_user():
        user_id = session.get("user_id")
        if user_id is None:
            return None
        user_record = get_user_by_id(user_id, db_path=app.config["DATABASE"])
        if user_record is None:
            session.clear()
        return user_record

    def login_required(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            user_record = current_user()
            if user_record is None:
                return redirect(url_for("login"))
            return view(*args, **kwargs)

        return wrapped

    def admin_required(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            user_record = current_user()
            if user_record is None or user_record["role"] != "admin":
                return redirect(url_for("admin_login"))
            return view(*args, **kwargs)

        return wrapped

    @app.route("/")
    def index():
        return render_template("index.html", current_user=current_user())

    @app.route("/create_user", methods=["GET", "POST"])
    def create_user():
        if request.method == "POST":
            username = request.form.get("username", "")
            password = request.form.get("password", "")
            success, message = create_user_account(
                username, password, role="user", db_path=app.config["DATABASE"]
            )
            if success:
                flash(message + " You can now log in.", "success")
                return redirect(url_for("login"))
            return render_template(
                "create_user.html", error=message, username=username.strip()
            ), 400
        return render_template("create_user.html")

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if request.method == "POST":
            username = request.form.get("username", "")
            password = request.form.get("password", "")
            user_record = authenticate_user(
                username, password, db_path=app.config["DATABASE"]
            )
            if user_record is not None:
                session.clear()
                session.permanent = True
                session["user_id"] = user_record["id"]
                session["username"] = user_record["username"]
                session["role"] = user_record["role"]
                return redirect(url_for("user"))
            return render_template(
                "login.html", error="Wrong username or password", username=username.strip()
            ), 401
        return render_template("login.html")

    @app.route("/admin_login", methods=["GET", "POST"])
    def admin_login():
        if request.method == "POST":
            username = request.form.get("username", "")
            password = request.form.get("password", "")
            admin_record = authenticate_user(
                username, password, required_role="admin", db_path=app.config["DATABASE"]
            )
            if admin_record is not None:
                session.clear()
                session.permanent = True
                session["user_id"] = admin_record["id"]
                session["username"] = admin_record["username"]
                session["role"] = admin_record["role"]
                return redirect(url_for("admin"))
            return render_template(
                "admin_login.html",
                error="Wrong username or password",
                username=username.strip(),
            ), 401
        return render_template("admin_login.html")

    @app.route("/user", methods=["GET"])
    @login_required
    def user():
        user_record = current_user()
        return render_template("user.html", username=user_record["username"], user=user_record)

    @app.route("/admin", methods=["GET"])
    @admin_required
    def admin():
        admin_record = current_user()
        users = list_users(role="user", db_path=app.config["DATABASE"])
        return render_template(
            "admin.html", username=admin_record["username"], users=users
        )

    @app.route("/admin/reset_password", methods=["GET", "POST"])
    @admin_required
    def reset_password():
        error = None
        success = None
        if request.method == "POST":
            username = request.form.get("username", "")
            new_password = request.form.get("password", "")
            ok, message = reset_user_password(
                username, new_password, db_path=app.config["DATABASE"]
            )
            if ok:
                success = message
            else:
                error = message

        users = list_users(role="user", db_path=app.config["DATABASE"])
        status_code = 400 if error else 200
        return (
            render_template(
                "admin_reset.html",
                users=users,
                error=error,
                success=success,
            ),
            status_code,
        )

    @app.route("/logout", methods=["POST"])
    def logout():
        session.clear()
        flash("You have been logged out.", "success")
        return redirect(url_for("index"))

    return app


app = create_app()

if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG", "0") == "1")
