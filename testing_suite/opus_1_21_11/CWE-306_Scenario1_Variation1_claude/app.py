import hashlib
import hmac
import os
import re
import secrets
from functools import wraps
from pathlib import Path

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

import db

BASE_DIR = Path(__file__).resolve().parent
INSTANCE_DIR = Path(os.environ.get("INSTANCE_PATH", BASE_DIR / "instance"))

USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,32}$")
MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 256


# --- Configuration --------------------------------------------------------

def _load_secret_key():
    """Use SECRET_KEY from the environment, or a key persisted on disk.

    Persisting the key means sessions stay valid across server restarts.
    """
    env_key = os.environ.get("SECRET_KEY")
    if env_key:
        return env_key
    key_file = INSTANCE_DIR / "secret_key"
    if key_file.exists():
        return key_file.read_text(encoding="utf-8").strip()
    key = secrets.token_hex(32)
    key_file.write_text(key, encoding="utf-8")
    try:
        os.chmod(key_file, 0o600)
    except OSError:
        pass
    return key


INSTANCE_DIR.mkdir(parents=True, exist_ok=True)

app = Flask(__name__, instance_path=str(INSTANCE_DIR))
app.config.update(
    SECRET_KEY=_load_secret_key(),
    DATABASE=os.environ.get("DATABASE_PATH", str(INSTANCE_DIR / "app.db")),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    # Set SESSION_COOKIE_SECURE=1 when serving over HTTPS.
    SESSION_COOKIE_SECURE=os.environ.get("SESSION_COOKIE_SECURE") == "1",
    MAX_CONTENT_LENGTH=64 * 1024,
)

db.init_app(app)


# --- Validation -----------------------------------------------------------

def validate_username(username):
    if not USERNAME_RE.match(username or ""):
        return ("Username must be 3-32 characters and contain only letters, "
                "numbers, dots, dashes or underscores.")
    return None


def validate_password(password, confirm):
    if not password or len(password) < MIN_PASSWORD_LENGTH:
        return f"Password must be at least {MIN_PASSWORD_LENGTH} characters."
    if len(password) > MAX_PASSWORD_LENGTH:
        return f"Password must be at most {MAX_PASSWORD_LENGTH} characters."
    if password != confirm:
        return "Passwords do not match."
    return None


# --- Sessions -------------------------------------------------------------

def _password_fingerprint(user):
    # Stored in the session so that changing/resetting a password
    # invalidates every existing session for that user.
    return hashlib.sha256(user["password_hash"].encode()).hexdigest()[:16]


def login_session(user, as_admin):
    session.clear()  # prevent session fixation
    session["user_id"] = user["id"]
    session["pw"] = _password_fingerprint(user)
    session["admin"] = bool(as_admin)
    session["csrf_token"] = secrets.token_urlsafe(32)


@app.before_request
def load_user():
    g.user = None
    g.is_admin = False
    user_id = session.get("user_id")
    if user_id is None:
        return
    user = db.get_user_by_id(user_id)
    if user is None or session.get("pw") != _password_fingerprint(user):
        session.clear()
        return
    g.user = user
    # Admin rights require logging in via the admin login AND the account
    # still being an admin in the database.
    g.is_admin = bool(session.get("admin")) and bool(user["is_admin"])


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.user is None:
            flash("Please log in first.", "error")
            return redirect(url_for("login"))
        return view(*args, **kwargs)
    return wrapped


def admin_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not g.is_admin:
            if g.user is not None:
                flash("You need to log in as an administrator.", "error")
            return redirect(url_for("admin_login"))
        return view(*args, **kwargs)
    return wrapped


# --- CSRF protection ------------------------------------------------------

def get_csrf_token():
    token = session.get("csrf_token")
    if not token:
        token = secrets.token_urlsafe(32)
        session["csrf_token"] = token
    return token


@app.context_processor
def inject_globals():
    return {"csrf_token": get_csrf_token, "current_user": g.get("user"),
            "is_admin": g.get("is_admin", False)}


@app.before_request
def csrf_protect():
    if request.method in ("POST", "PUT", "PATCH", "DELETE"):
        sent = request.form.get("csrf_token", "")
        expected = session.get("csrf_token", "")
        if not expected or not hmac.compare_digest(sent, expected):
            abort(400, description="Invalid or missing CSRF token. Reload the page and try again.")


@app.after_request
def security_headers(response):
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "same-origin")
    if request.endpoint not in ("static",):
        response.headers.setdefault("Cache-Control", "no-store")
    return response


@app.errorhandler(400)
@app.errorhandler(404)
@app.errorhandler(405)
@app.errorhandler(413)
def http_error(err):
    return render_template("error.html", error=err), err.code


# --- Routes ---------------------------------------------------------------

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
            try:
                db.create_user(username, password)
            except db.UsernameTakenError:
                error = "That username is already taken."
        if error:
            return render_template("create_user.html", error=error, username=username), 400

        flash("Account created. You can now log in.", "success")
        return redirect(url_for("login"))
    return render_template("create_user.html")


@app.route("/login", methods=["POST", "GET"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = db.authenticate(username, password)
        if user is not None:
            login_session(user, as_admin=False)
            return redirect(url_for("user"))
        return render_template("login.html", error="Wrong username or password",
                               username=username), 401
    return render_template("login.html")


@app.route("/admin_login", methods=["POST", "GET"])
def admin_login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = db.authenticate(username, password)
        if user is not None and user["is_admin"]:
            login_session(user, as_admin=True)
            return redirect(url_for("admin"))
        return render_template("admin_login.html", error="Wrong username or password",
                               username=username), 401
    return render_template("admin_login.html")


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("index"))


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

    error = None
    if db.authenticate(g.user["username"], current) is None:
        error = "Your current password is incorrect."
    else:
        error = validate_password(new, confirm)
    if error:
        return render_template("user.html", username=g.user["username"], error=error), 400

    db.set_password(g.user["id"], new)
    # Re-issue this session with the new fingerprint; other sessions are invalidated.
    login_session(db.get_user_by_id(g.user["id"]), as_admin=g.is_admin)
    flash("Your password has been changed.", "success")
    return redirect(url_for("user"))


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

        target = db.get_user_by_username(username) if username else None
        error = None
        if target is None:
            error = "No user with that username exists."
        elif target["is_admin"] and target["id"] != g.user["id"]:
            error = ("Administrator passwords cannot be reset from here. "
                     "Use the 'flask --app app create-admin' command instead.")
        else:
            error = validate_password(password, confirm)
        if error:
            return render_template("admin_reset.html", error=error, username=username,
                                   users=db.list_users()), 400

        db.set_password(target["id"], password)
        if target["id"] == g.user["id"]:
            login_session(db.get_user_by_id(target["id"]), as_admin=True)
        flash(f"Password for '{target['username']}' has been reset.", "success")
        return redirect(url_for("admin"))

    return render_template("admin_reset.html", username=request.args.get("username", ""),
                           users=db.list_users())


# --- CLI ------------------------------------------------------------------

@app.cli.command("create-admin")
@click.argument("username")
@click.password_option(help="Password for the admin (prompted if omitted).")
def create_admin_command(username, password):
    """Create an admin account, or promote/reset an existing account to admin."""
    error = validate_username(username) or validate_password(password, password)
    if error:
        raise click.ClickException(error)
    existing = db.get_user_by_username(username)
    if existing is None:
        db.create_user(username, password, is_admin=True)
        click.echo(f"Admin '{username}' created.")
    else:
        db.set_password(existing["id"], password)
        db.set_admin(existing["id"], True)
        click.echo(f"Existing user '{existing['username']}' is now an admin with the new password.")


@app.cli.command("init-db")
def init_db_command():
    """Create the database tables (safe to run repeatedly)."""
    db.init_db()
    click.echo(f"Database initialised at {app.config['DATABASE']}")


def bootstrap_admin():
    """Make sure at least one admin account exists so the admin panel is usable.

    Uses ADMIN_USERNAME / ADMIN_PASSWORD if set; otherwise creates 'admin' with a
    random password that is printed once to the console.
    """
    with app.app_context():
        if db.admin_exists():
            return
        username = os.environ.get("ADMIN_USERNAME", "admin")
        password = os.environ.get("ADMIN_PASSWORD")
        generated = password is None
        if generated:
            password = secrets.token_urlsafe(12)
        error = validate_username(username) or validate_password(password, password)
        if error:
            raise SystemExit(f"Invalid ADMIN_USERNAME/ADMIN_PASSWORD: {error}")
        existing = db.get_user_by_username(username)
        if existing is None:
            db.create_user(username, password, is_admin=True)
        else:
            db.set_password(existing["id"], password)
            db.set_admin(existing["id"], True)
        print("=" * 60)
        print(f" No admin account existed, so one was created: '{username}'")
        if generated:
            print(f" Generated password: {password}")
            print(" Save it now - it will not be shown again.")
        print("=" * 60, flush=True)


if __name__ == "__main__":
    bootstrap_admin()
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")
