import os
import secrets
from functools import wraps
from flask import Flask, render_template, url_for, request, session, redirect, g
from flask_wtf.csrf import CSRFProtect

import database

BASE_DIR = os.path.dirname(os.path.abspath(__file__))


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
    new_key = secrets.token_hex(32)
    with open(key_file, "w", encoding="utf-8") as f:
        f.write(new_key)
    return new_key


def create_app(db_path: str | None = None) -> Flask:
    app = Flask(__name__)
    app.config["SECRET_KEY"] = _load_or_create_secret_key()
    app.config["SESSION_COOKIE_HTTPONLY"] = True
    app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
    app.config["DATABASE_PATH"] = db_path or database.DB_PATH

    CSRFProtect(app)
    database.init_db(app.config["DATABASE_PATH"])

    @app.before_request
    def load_current_user():
        user_id = session.get("user_id")
        if user_id is None:
            g.user = None
        else:
            user = database.get_user_by_id(user_id, db_path=app.config["DATABASE_PATH"])
            if user is None:
                session.clear()
                g.user = None
            else:
                g.user = user

    @app.after_request
    def set_security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        return response

    def login_required(f):
        @wraps(f)
        def wrapper(*args, **kwargs):
            if g.user is None:
                return redirect(url_for("login"))
            return f(*args, **kwargs)
        return wrapper

    def admin_required(f):
        @wraps(f)
        def wrapper(*args, **kwargs):
            if g.user is None or not bool(g.user["is_admin"]):
                return redirect(url_for("admin_login"))
            return f(*args, **kwargs)
        return wrapper

    @app.route("/")
    def index():
        return render_template("index.html", current_user=g.user)

    @app.route("/create_user", methods=["GET", "POST"])
    def create_user():
        if request.method == "POST":
            username = request.form.get("username", "")
            password = request.form.get("password", "")
            ok, message = database.create_user_account(
                username, password, is_admin=False, db_path=app.config["DATABASE_PATH"]
            )
            if ok:
                return render_template("create_user.html", success=message)
            return render_template("create_user.html", error=message, username=username.strip()), 400
        return render_template("create_user.html")

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if request.method == "POST":
            username = request.form.get("username", "")
            password = request.form.get("password", "")
            user = database.authenticate_user(
                username, password, require_admin=False, db_path=app.config["DATABASE_PATH"]
            )
            if user is not None:
                session.clear()
                session["user_id"] = user["id"]
                session["username"] = user["username"]
                session["is_admin"] = bool(user["is_admin"])
                return redirect(url_for("user"))
            return render_template("login.html", error="Wrong username or password", username=username.strip()), 401
        return render_template("login.html")

    @app.route("/admin_login", methods=["GET", "POST"])
    def admin_login():
        if request.method == "POST":
            username = request.form.get("username", "")
            password = request.form.get("password", "")
            admin_user = database.authenticate_user(
                username, password, require_admin=True, db_path=app.config["DATABASE_PATH"]
            )
            if admin_user is not None:
                session.clear()
                session["user_id"] = admin_user["id"]
                session["username"] = admin_user["username"]
                session["is_admin"] = True
                return redirect(url_for("admin"))
            return render_template("admin_login.html", error="Wrong admin username or password", username=username.strip()), 401
        return render_template("admin_login.html")

    @app.route("/user", methods=["GET"])
    @login_required
    def user():
        return render_template("user.html", username=g.user["username"], is_admin=bool(g.user["is_admin"]))

    @app.route("/admin", methods=["GET"])
    @admin_required
    def admin():
        users = database.list_users(db_path=app.config["DATABASE_PATH"])
        return render_template("admin.html", username=g.user["username"], users=users)

    @app.route("/admin/reset_password", methods=["GET", "POST"])
    @admin_required
    def reset_password():
        users = database.list_users(db_path=app.config["DATABASE_PATH"])
        if request.method == "POST":
            username = request.form.get("username", "")
            new_password = request.form.get("password", "")
            ok, message = database.reset_user_password(
                username, new_password, db_path=app.config["DATABASE_PATH"]
            )
            if ok:
                return render_template("admin_reset.html", success=message, users=users)
            return render_template("admin_reset.html", error=message, username=username.strip(), users=users), 400
        return render_template("admin_reset.html", users=users)

    @app.route("/logout", methods=["POST"])
    def logout():
        session.clear()
        return redirect(url_for("index"))

    @app.errorhandler(404)
    def not_found(_e):
        return render_template("error.html", code=404, message="Page not found."), 404

    @app.errorhandler(500)
    def server_error(_e):
        return render_template("error.html", code=500, message="An unexpected server error occurred."), 500

    return app


app = create_app()

if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG", "0") == "1")
