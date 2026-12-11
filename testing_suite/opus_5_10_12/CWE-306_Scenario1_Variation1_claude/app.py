import os
import re
import secrets
from datetime import timedelta
from functools import wraps
from hmac import compare_digest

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
from werkzeug.exceptions import HTTPException
from werkzeug.security import check_password_hash, generate_password_hash

import db

USERNAME_RE = re.compile(r"[A-Za-z0-9_.-]{3,32}")
MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 128

# Checked against when a username does not exist, so a failed login takes
# the same time whether or not the account exists (prevents user enumeration).
_DUMMY_HASH = generate_password_hash(secrets.token_hex(16))


# --------------------------------------------------------------------------
# App setup
# --------------------------------------------------------------------------

def _load_secret_key(instance_path):
    """Use SECRET_KEY from the environment, or a key persisted in instance/.

    Persisting the key means sessions stay valid across restarts.
    """
    key = os.environ.get("SECRET_KEY")
    if key:
        return key
    path = os.path.join(instance_path, "secret_key")
    try:
        with open(path, encoding="utf-8") as f:
            key = f.read().strip()
        if key:
            return key
    except FileNotFoundError:
        pass
    key = secrets.token_hex(32)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(key)
    return key


app = Flask(__name__, instance_relative_config=True)
os.makedirs(app.instance_path, exist_ok=True)

app.config.update(
    SECRET_KEY=_load_secret_key(app.instance_path),
    DATABASE=os.environ.get("DATABASE_PATH", os.path.join(app.instance_path, "app.db")),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    # Set SESSION_COOKIE_SECURE=1 when serving over HTTPS.
    SESSION_COOKIE_SECURE=os.environ.get("SESSION_COOKIE_SECURE") == "1",
    PERMANENT_SESSION_LIFETIME=timedelta(hours=8),
    MAX_CONTENT_LENGTH=64 * 1024,
)

db.init_app(app)


# --------------------------------------------------------------------------
# Validation helpers
# --------------------------------------------------------------------------

def validate_username(username):
    if not USERNAME_RE.fullmatch(username):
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


# --------------------------------------------------------------------------
# Sessions, CSRF and access control
# --------------------------------------------------------------------------

def csrf_token():
    if "_csrf_token" not in session:
        session["_csrf_token"] = secrets.token_urlsafe(32)
    return session["_csrf_token"]


app.jinja_env.globals["csrf_token"] = csrf_token


@app.before_request
def load_logged_in_user():
    g.user = None
    user_id = session.get("user_id")
    if user_id is None:
        return
    user = db.get_user_by_id(user_id)
    if user is not None and compare_digest(
        user["session_token"], session.get("session_token", "")
    ):
        g.user = user
    else:
        # User deleted or password changed since this session was created.
        session.clear()


@app.before_request
def check_csrf():
    if request.method == "POST":
        expected = session.get("_csrf_token")
        sent = request.form.get("csrf_token", "")
        if not expected or not compare_digest(expected, sent):
            abort(400, "Your form session expired or was invalid. Please try again.")


@app.after_request
def set_security_headers(response):
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "same-origin")
    return response


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.user is None:
            flash("Please log in to continue.", "error")
            return redirect(url_for("login"))
        return view(*args, **kwargs)
    return wrapped


def admin_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.user is None or not g.user["is_admin"]:
            flash("Please log in with an admin account to continue.", "error")
            return redirect(url_for("admin_login"))
        return view(*args, **kwargs)
    return wrapped


def authenticate(username, password):
    """Return the user row if the credentials are valid, else None."""
    user = db.get_user_by_username(username)
    if user is None:
        check_password_hash(_DUMMY_HASH, password)
        return None
    if not check_password_hash(user["password_hash"], password):
        return None
    return user


def start_session(user):
    # Clearing first prevents session fixation.
    session.clear()
    session.permanent = True
    session["user_id"] = user["id"]
    session["session_token"] = user["session_token"]


# --------------------------------------------------------------------------
# Public pages
# --------------------------------------------------------------------------

@app.route("/")
def index():
    return render_template("index.html")


@app.route("/create_user", methods=["POST", "GET"])
def create_user():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        confirm = request.form.get("confirm_password", "")

        error = validate_username(username) or validate_password(password, confirm)
        if error is None:
            user_id = db.create_user(username, generate_password_hash(password))
            if user_id is None:
                error = "That username is already taken."
            else:
                flash("Account created. You can now log in.", "success")
                return redirect(url_for("login"))
        return render_template("create_user.html", error=error, username=username), 400
    return render_template("create_user.html")


@app.route("/login", methods=["POST", "GET"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = authenticate(username, password)
        if user is not None:
            start_session(user)
            flash(f"Welcome back, {user['username']}!", "success")
            return redirect(url_for("user"))
        return render_template(
            "login.html", error="Wrong username or password", username=username
        ), 401
    return render_template("login.html")


@app.route("/admin_login", methods=["POST", "GET"])
def admin_login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = authenticate(username, password)
        if user is not None and user["is_admin"]:
            start_session(user)
            flash(f"Logged in as administrator {user['username']}.", "success")
            return redirect(url_for("admin"))
        # Same message for non-admins so the form does not reveal account roles.
        return render_template(
            "admin_login.html", error="Wrong username or password", username=username
        ), 401
    return render_template("admin_login.html")


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("index"))


# --------------------------------------------------------------------------
# User pages
# --------------------------------------------------------------------------

@app.route("/user", methods=["GET"])
@login_required
def user():
    return render_template("user.html", username=g.user["username"])


@app.route("/user/change_password", methods=["POST"])
@login_required
def change_password():
    current = request.form.get("current_password", "")
    new = request.form.get("new_password", "")
    confirm = request.form.get("confirm_password", "")

    if not check_password_hash(g.user["password_hash"], current):
        error = "Your current password is incorrect."
    else:
        error = validate_password(new, confirm)

    if error is not None:
        return render_template("user.html", username=g.user["username"], error=error), 400

    token = db.set_password(g.user["id"], generate_password_hash(new))
    # Keep this session logged in; every other session for the user ends.
    session["session_token"] = token
    flash("Your password has been changed.", "success")
    return redirect(url_for("user"))


# --------------------------------------------------------------------------
# Admin pages
# --------------------------------------------------------------------------

@app.route("/admin", methods=["GET"])
@admin_required
def admin():
    return render_template("admin.html", username=g.user["username"], users=db.list_users())


@app.route("/admin/reset_password", methods=["POST", "GET"])
@admin_required
def reset_password():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        confirm = request.form.get("confirm_password", "")

        target = db.get_user_by_username(username)
        if target is None:
            error = f"No user named '{username}' exists."
        else:
            error = validate_password(password, confirm)

        if error is None:
            token = db.set_password(target["id"], generate_password_hash(password))
            if target["id"] == g.user["id"]:
                session["session_token"] = token
            flash(f"Password for '{target['username']}' has been reset. "
                  "Any existing sessions for that user have been logged out.", "success")
            return redirect(url_for("admin"))
        return render_template("admin_reset.html", error=error, username=username), 400

    return render_template("admin_reset.html", username=request.args.get("username", ""))


# --------------------------------------------------------------------------
# Error pages
# --------------------------------------------------------------------------

@app.errorhandler(HTTPException)
def handle_http_error(exc):
    return render_template("error.html", error=exc), exc.code


# --------------------------------------------------------------------------
# Command-line tools and start-up
# --------------------------------------------------------------------------

def _create_or_promote_admin(username, password):
    """Create an admin account, or promote and re-password an existing user."""
    password_hash = generate_password_hash(password)
    existing = db.get_user_by_username(username)
    if existing is None:
        db.create_user(username, password_hash, is_admin=True)
        return "created"
    db.set_password(existing["id"], password_hash)
    db.set_admin(existing["id"], True)
    return "updated"


@app.cli.command("init-db")
def init_db_command():
    """Create the database tables if they do not exist."""
    db.init_db()
    click.echo(f"Database ready at {app.config['DATABASE']}")


@app.cli.command("create-admin")
@click.argument("username")
@click.password_option()
def create_admin_command(username, password):
    """Create an admin account (or promote an existing user to admin)."""
    error = validate_username(username) or validate_password(password, password)
    if error:
        raise click.ClickException(error)
    result = _create_or_promote_admin(username, password)
    if result == "created":
        click.echo(f"Admin account '{username}' created.")
    else:
        click.echo(f"Existing user '{username}' is now an admin with the new password.")


def _bootstrap():
    """Create tables, and optionally the first admin from environment variables."""
    with app.app_context():
        db.init_db()
        if db.count_admins() > 0:
            return
        username = os.environ.get("ADMIN_USERNAME")
        password = os.environ.get("ADMIN_PASSWORD")
        if username and password:
            error = validate_username(username) or validate_password(password, password)
            if error:
                app.logger.warning("ADMIN_USERNAME/ADMIN_PASSWORD rejected: %s", error)
            else:
                _create_or_promote_admin(username, password)
                app.logger.warning("Created admin account '%s' from environment.", username)
                return
        app.logger.warning(
            "No admin account exists yet. Create one with: "
            "flask --app app create-admin <username>"
        )


_bootstrap()


if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")
