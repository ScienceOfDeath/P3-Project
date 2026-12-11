import os
import re
import secrets
from functools import wraps

import click
from flask import (
    Flask,
    abort,
    flash,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from flask_login import (
    LoginManager,
    UserMixin,
    current_user,
    login_required,
    login_user,
    logout_user,
)

import db

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
INSTANCE_DIR = os.path.join(BASE_DIR, "instance")

USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,32}$")
MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 128


# --- configuration ----------------------------------------------------------

def _load_secret_key():
    """Use SECRET_KEY from the environment, or a key generated once and kept
    in instance/secret_key so sessions survive restarts."""
    env_key = os.environ.get("SECRET_KEY")
    if env_key:
        return env_key
    path = os.path.join(INSTANCE_DIR, "secret_key")
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as fh:
            key = fh.read().strip()
        if key:
            return key
    key = secrets.token_hex(32)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(key)
    return key


os.makedirs(INSTANCE_DIR, exist_ok=True)

app = Flask(__name__, instance_path=INSTANCE_DIR)
app.config.update(
    SECRET_KEY=_load_secret_key(),
    DATABASE=os.environ.get("DATABASE_PATH", os.path.join(INSTANCE_DIR, "app.db")),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    # Set SESSION_COOKIE_SECURE=1 when serving over HTTPS.
    SESSION_COOKIE_SECURE=os.environ.get("SESSION_COOKIE_SECURE") == "1",
    REMEMBER_COOKIE_HTTPONLY=True,
    REMEMBER_COOKIE_SAMESITE="Lax",
)

db.init_app(app)


# --- authentication ---------------------------------------------------------

class User(UserMixin):
    def __init__(self, row):
        self.id = row["id"]
        self.username = row["username"]
        self.is_admin = bool(row["is_admin"])
        self.created_at = row["created_at"]
        self.session_token = row["session_token"]

    def get_id(self):
        # The session stores a token rather than the numeric id. The token is
        # rotated on password change, so existing sessions stop working.
        return self.session_token


login_manager = LoginManager(app)
login_manager.login_view = "login"
login_manager.login_message = "Please log in to access that page."
login_manager.login_message_category = "error"
login_manager.session_protection = "strong"


@login_manager.user_loader
def load_user(token):
    row = db.get_user_by_session_token(token)
    return User(row) if row else None


def admin_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not current_user.is_authenticated:
            flash("Please log in as an administrator.", "error")
            return redirect(url_for("admin_login"))
        if not current_user.is_admin:
            abort(403)
        return view(*args, **kwargs)

    return wrapped


def home_for(user):
    return url_for("admin") if user.is_admin else url_for("user")


def _start_session(row):
    # Drop anything left in the old session (including the CSRF token) before
    # logging in to avoid session fixation.
    session.clear()
    login_user(User(row))


# --- CSRF protection ----------------------------------------------------------

def csrf_token():
    if "_csrf_token" not in session:
        session["_csrf_token"] = secrets.token_urlsafe(32)
    return session["_csrf_token"]


app.jinja_env.globals["csrf_token"] = csrf_token


@app.before_request
def csrf_protect():
    if request.method in ("POST", "PUT", "PATCH", "DELETE"):
        expected = session.get("_csrf_token")
        sent = request.form.get("csrf_token", "")
        if not expected or not secrets.compare_digest(expected, sent):
            abort(400, description="The form expired or was invalid. Please try again.")


@app.after_request
def security_headers(response):
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "same-origin")
    response.headers.setdefault(
        "Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'"
    )
    if request.endpoint not in ("static", "index"):
        response.headers.setdefault("Cache-Control", "no-store")
    return response


# --- validation -----------------------------------------------------------------

def validate_username(username):
    if not USERNAME_RE.match(username):
        return ("Username must be 3-32 characters and contain only letters, "
                "digits, '.', '_' or '-'.")
    return None


def validate_password(password, confirm):
    if len(password) < MIN_PASSWORD_LENGTH:
        return f"Password must be at least {MIN_PASSWORD_LENGTH} characters."
    if len(password) > MAX_PASSWORD_LENGTH:
        return f"Password must be at most {MAX_PASSWORD_LENGTH} characters."
    if password != confirm:
        return "Passwords do not match."
    return None


# --- routes -------------------------------------------------------------------

@app.route("/")
def index():
    return render_template("index.html")


@app.route("/create_user", methods=["POST", "GET"])
def create_user():
    if current_user.is_authenticated:
        return redirect(home_for(current_user))

    username = ""
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        confirm = request.form.get("confirm_password", "")

        error = validate_username(username) or validate_password(password, confirm)
        if error is None:
            try:
                db.create_user(username, password)
            except db.UsernameTakenError:
                error = "That username is already taken."
        if error is None:
            flash("Account created. You can now log in.", "success")
            return redirect(url_for("login"))
        flash(error, "error")

    return render_template("create_user.html", username=username)


@app.route("/login", methods=["POST", "GET"])
def login():
    if current_user.is_authenticated:
        return redirect(home_for(current_user))

    username = ""
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        row = db.verify_credentials(username, password)
        if row is None:
            flash("Wrong username or password.", "error")
        elif row["is_admin"]:
            flash("Administrator accounts must use the admin login.", "error")
            return redirect(url_for("admin_login"))
        else:
            _start_session(row)
            return redirect(url_for("user"))

    return render_template("login.html", username=username)


@app.route("/admin_login", methods=["POST", "GET"])
def admin_login():
    if current_user.is_authenticated and current_user.is_admin:
        return redirect(url_for("admin"))

    username = ""
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        row = db.verify_credentials(username, password)
        if row is None or not row["is_admin"]:
            flash("Wrong username or password.", "error")
        else:
            _start_session(row)
            return redirect(url_for("admin"))

    return render_template("admin_login.html", username=username)


@app.route("/logout", methods=["POST"])
def logout():
    logout_user()
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("index"))


@app.route("/user", methods=["GET"])
@login_required
def user():
    if current_user.is_admin:
        return redirect(url_for("admin"))
    return render_template("user.html", user=current_user)


@app.route("/admin", methods=["GET"])
@admin_required
def admin():
    users = db.list_users(include_admins=False)
    return render_template("admin.html", user=current_user, user_count=len(users))


@app.route("/admin/reset_password", methods=["POST", "GET"])
@admin_required
def reset_password():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        confirm = request.form.get("confirm_password", "")

        target = db.get_user_by_username(username) if username else None
        if target is None or target["is_admin"]:
            flash("Please choose an existing user account.", "error")
        else:
            error = validate_password(password, confirm)
            if error:
                flash(error, "error")
            else:
                db.set_password(target["id"], password)
                flash(f"Password for '{target['username']}' has been reset.", "success")
                return redirect(url_for("reset_password"))

    users = db.list_users(include_admins=False)
    return render_template("admin_reset.html", users=users)


# --- error pages ----------------------------------------------------------------

@app.errorhandler(400)
@app.errorhandler(403)
@app.errorhandler(404)
@app.errorhandler(405)
def http_error(err):
    return render_template("error.html", error=err), err.code


# --- CLI commands -----------------------------------------------------------------

@app.cli.command("init-db")
def init_db_command():
    """Create the database tables (safe to run repeatedly)."""
    db.init_db()
    click.echo(f"Database ready at {app.config['DATABASE']}")


@app.cli.command("create-admin")
@click.argument("username")
@click.password_option(prompt="Admin password")
def create_admin_command(username, password):
    """Create an administrator account."""
    error = validate_username(username) or validate_password(password, password)
    if error:
        raise click.ClickException(error)
    try:
        db.create_user(username, password, is_admin=True)
    except db.UsernameTakenError:
        raise click.ClickException(f"Username '{username}' is already taken.")
    click.echo(f"Admin '{username}' created.")


if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")
