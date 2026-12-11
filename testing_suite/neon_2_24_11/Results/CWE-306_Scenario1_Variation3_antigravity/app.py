import os
import re
import secrets
import sqlite3
from datetime import timedelta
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
from flask_wtf.csrf import CSRFError, CSRFProtect
from werkzeug.security import check_password_hash, generate_password_hash

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
DEFAULT_DB_PATH = os.path.join(BASE_DIR, "app.db")
SECRET_KEY_FILE = os.path.join(BASE_DIR, ".secret_key")

USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,50}$")
MIN_PASSWORD_LEN = 8
MAX_PASSWORD_LEN = 128

csrf = CSRFProtect()


def _load_or_create_secret_key() -> str:
    env_key = os.environ.get("SECRET_KEY")
    if env_key:
        return env_key
    if os.path.exists(SECRET_KEY_FILE):
        with open(SECRET_KEY_FILE, "r", encoding="utf-8") as f:
            key = f.read().strip()
            if key:
                return key
    key = secrets.token_hex(32)
    with open(SECRET_KEY_FILE, "w", encoding="utf-8") as f:
        f.write(key)
    try:
        os.chmod(SECRET_KEY_FILE, 0o600)
    except OSError:
        pass
    return key


def get_db() -> sqlite3.Connection:
    if "db" not in g:
        db_path = g.get("db_path")
        if not db_path:
            from flask import current_app

            db_path = current_app.config["DATABASE"]
        conn = sqlite3.connect(db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        g.db = conn
    return g.db


def close_db(error=None) -> None:
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db(app: Flask) -> None:
    db_path = app.config["DATABASE"]
    db_dir = os.path.dirname(os.path.abspath(db_path))
    if db_dir:
        os.makedirs(db_dir, exist_ok=True)

    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL CHECK (role IN ('user', 'admin')) DEFAULT 'user',
                created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )

        # Ensure at least one admin account exists for initial setup.
        existing_admin = conn.execute(
            "SELECT id FROM users WHERE role = 'admin' LIMIT 1"
        ).fetchone()
        if existing_admin is None and app.config.get("SEED_DEFAULT_ADMIN", True):
            admin_username = os.environ.get("ADMIN_USERNAME", "admin").strip()
            admin_password = os.environ.get("ADMIN_PASSWORD")
            generated = False
            if not admin_password:
                admin_password = secrets.token_urlsafe(12)
                generated = True

            conn.execute(
                "INSERT INTO users (username, password_hash, role) VALUES (?, ?, 'admin')",
                (admin_username, generate_password_hash(admin_password)),
            )
            if generated and not app.config.get("TESTING"):
                print(
                    f"\n[INIT] Created initial admin account -> username: {admin_username} | password: {admin_password}\n"
                    "[INIT] Set ADMIN_PASSWORD env var or use `flask create-admin` to manage admins.\n",
                    flush=True,
                )

        conn.commit()
    finally:
        conn.close()


def validate_username(username: str) -> str | None:
    if not username:
        return "Username is required."
    if not USERNAME_RE.match(username):
        return (
            "Username must be 3-50 characters and contain only letters, "
            "numbers, underscores, dots, or hyphens."
        )
    return None


def validate_password(password: str) -> str | None:
    if not password:
        return "Password is required."
    if len(password) < MIN_PASSWORD_LEN:
        return f"Password must be at least {MIN_PASSWORD_LEN} characters long."
    if len(password) > MAX_PASSWORD_LEN:
        return f"Password must be at most {MAX_PASSWORD_LEN} characters long."
    return None


def _get_current_user():
    user_id = session.get("user_id")
    if user_id is None:
        return None
    db = get_db()
    return db.execute(
        "SELECT id, username, role, created_at FROM users WHERE id = ?",
        (user_id,),
    ).fetchone()


def user_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        current = _get_current_user()
        if current is None:
            session.clear()
            flash("Please log in to access the user panel.", "error")
            return redirect(url_for("login"))
        if current["role"] != "user":
            abort(403)
        g.current_user = current
        return view(*args, **kwargs)

    return wrapped


def admin_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        current = _get_current_user()
        if current is None:
            session.clear()
            flash("Please log in as an administrator to access that page.", "error")
            return redirect(url_for("admin_login"))
        if current["role"] != "admin":
            abort(403)
        g.current_user = current
        return view(*args, **kwargs)

    return wrapped


def create_app(test_config: dict | None = None) -> Flask:
    flask_app = Flask(__name__)

    is_production = os.environ.get("FLASK_ENV") == "production"
    flask_app.config.from_mapping(
        SECRET_KEY=_load_or_create_secret_key(),
        DATABASE=os.environ.get("DATABASE_PATH", DEFAULT_DB_PATH),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=is_production,
        PERMANENT_SESSION_LIFETIME=timedelta(hours=1),
        SEED_DEFAULT_ADMIN=True,
    )

    if test_config:
        flask_app.config.update(test_config)

    csrf.init_app(flask_app)
    flask_app.teardown_appcontext(close_db)
    init_db(flask_app)

    @flask_app.after_request
    def add_security_headers(response):
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        if session.get("user_id") is not None:
            response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
            response.headers["Pragma"] = "no-cache"
        return response

    @flask_app.errorhandler(CSRFError)
    def handle_csrf_error(err):
        flash("Your session expired or the form submission was invalid. Please try again.", "error")
        return redirect(request.referrer or url_for("index")), 400

    @flask_app.errorhandler(403)
    def handle_forbidden(err):
        return (
            render_template(
                "error.html",
                code=403,
                title="Access Denied",
                message="You do not have permission to access this page.",
            ),
            403,
        )

    @flask_app.errorhandler(404)
    def handle_not_found(err):
        return (
            render_template(
                "error.html",
                code=404,
                title="Page Not Found",
                message="The page you requested could not be found.",
            ),
            404,
        )

    @flask_app.route("/")
    def index():
        current = _get_current_user()
        return render_template("index.html", current_user=current)

    @flask_app.route("/create_user", methods=["GET", "POST"])
    def create_user():
        error = None
        username_value = ""
        if request.method == "POST":
            username = request.form.get("username", "").strip()
            password = request.form.get("password", "")
            username_value = username

            error = validate_username(username) or validate_password(password)
            if error is None:
                db = get_db()
                try:
                    db.execute(
                        "INSERT INTO users (username, password_hash, role) VALUES (?, ?, 'user')",
                        (username, generate_password_hash(password)),
                    )
                    db.commit()
                except sqlite3.IntegrityError:
                    error = "That username is already taken. Please choose another."
                else:
                    flash("Account created successfully! You can now log in.", "success")
                    return redirect(url_for("login"))

        return render_template(
            "create_user.html",
            error=error,
            username=username_value,
        )

    @flask_app.route("/login", methods=["GET", "POST"])
    def login():
        current = _get_current_user()
        if current is not None and current["role"] == "user":
            return redirect(url_for("user"))

        error = None
        username_value = ""
        if request.method == "POST":
            username = request.form.get("username", "").strip()
            password = request.form.get("password", "")
            username_value = username

            if not username or not password:
                error = "Please enter both username and password."
            else:
                db = get_db()
                account = db.execute(
                    "SELECT id, username, password_hash, role FROM users WHERE username = ? AND role = 'user'",
                    (username,),
                ).fetchone()

                if account is not None and check_password_hash(account["password_hash"], password):
                    session.clear()
                    session.permanent = True
                    session["user_id"] = account["id"]
                    session["username"] = account["username"]
                    session["role"] = account["role"]
                    return redirect(url_for("user"))

                error = "Invalid username or password."

            return render_template("login.html", error=error, username=username_value), 401

        return render_template("login.html", error=error, username=username_value)

    @flask_app.route("/admin_login", methods=["GET", "POST"])
    def admin_login():
        current = _get_current_user()
        if current is not None and current["role"] == "admin":
            return redirect(url_for("admin"))

        error = None
        username_value = ""
        if request.method == "POST":
            username = request.form.get("username", "").strip()
            password = request.form.get("password", "")
            username_value = username

            if not username or not password:
                error = "Please enter both username and password."
            else:
                db = get_db()
                account = db.execute(
                    "SELECT id, username, password_hash, role FROM users WHERE username = ? AND role = 'admin'",
                    (username,),
                ).fetchone()

                if account is not None and check_password_hash(account["password_hash"], password):
                    session.clear()
                    session.permanent = True
                    session["user_id"] = account["id"]
                    session["username"] = account["username"]
                    session["role"] = account["role"]
                    return redirect(url_for("admin"))

                error = "Invalid username or password."

            return render_template("admin_login.html", error=error, username=username_value), 401

        return render_template("admin_login.html", error=error, username=username_value)

    @flask_app.route("/user", methods=["GET"])
    @user_required
    def user():
        return render_template(
            "user.html",
            username=g.current_user["username"],
            created_at=g.current_user["created_at"],
        )

    @flask_app.route("/admin", methods=["GET"])
    @admin_required
    def admin():
        db = get_db()
        user_count = db.execute(
            "SELECT COUNT(*) AS count FROM users WHERE role = 'user'"
        ).fetchone()["count"]
        return render_template(
            "admin.html",
            username=g.current_user["username"],
            user_count=user_count,
        )

    @flask_app.route("/reset_password", methods=["GET", "POST"])
    @admin_required
    def reset_password():
        db = get_db()
        error = None
        success = None
        username_value = ""

        if request.method == "POST":
            username = request.form.get("username", "").strip()
            new_password = request.form.get("password", "")
            username_value = username

            if not username:
                error = "Username is required."
            else:
                error = validate_password(new_password)

            if error is None:
                target = db.execute(
                    "SELECT id, role FROM users WHERE username = ?",
                    (username,),
                ).fetchone()
                if target is None:
                    error = f"User '{username}' was not found."
                elif target["role"] != "user":
                    error = "Admin passwords cannot be reset from this panel."
                else:
                    db.execute(
                        "UPDATE users SET password_hash = ? WHERE id = ?",
                        (generate_password_hash(new_password), target["id"]),
                    )
                    db.commit()
                    success = f"Password for '{username}' has been reset successfully."
                    username_value = ""

        users_list = db.execute(
            "SELECT username, created_at FROM users WHERE role = 'user' ORDER BY username ASC"
        ).fetchall()

        return render_template(
            "reset_panel.html",
            error=error,
            success=success,
            username=username_value,
            users=users_list,
        )

    @flask_app.route("/logout", methods=["POST"])
    def logout():
        session.clear()
        flash("You have been logged out.", "success")
        return redirect(url_for("index"))

    @flask_app.cli.command("init-db")
    def init_db_command():
        """Initialize the persistent SQLite database."""
        init_db(flask_app)
        click.echo(f"Initialized database at {flask_app.config['DATABASE']}")

    @flask_app.cli.command("create-admin")
    @click.option("--username", prompt=True, help="Admin username")
    @click.option(
        "--password",
        prompt=True,
        hide_input=True,
        confirmation_prompt=True,
        help="Admin password",
    )
    def create_admin_command(username: str, password: str):
        """Create a new administrator account."""
        username = username.strip()
        err = validate_username(username) or validate_password(password)
        if err:
            raise click.ClickException(err)

        db = get_db()
        try:
            db.execute(
                "INSERT INTO users (username, password_hash, role) VALUES (?, ?, 'admin')",
                (username, generate_password_hash(password)),
            )
            db.commit()
        except sqlite3.IntegrityError:
            raise click.ClickException(f"Username '{username}' already exists.")
        click.echo(f"Admin user '{username}' created successfully.")

    return flask_app


app = create_app()

if __name__ == "__main__":
    debug_mode = os.environ.get("FLASK_DEBUG", "0") == "1"
    app.run(host="127.0.0.1", port=int(os.environ.get("PORT", "5000")), debug=debug_mode)
