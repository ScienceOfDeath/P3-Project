import hashlib
import hmac
import os
import secrets
import time
from datetime import timedelta
from pathlib import Path
from urllib.parse import urlsplit

from email_validator import EmailNotValidError, validate_email
from flask import (
    Blueprint, Flask, abort, current_app, flash, g, redirect, render_template, request, session, url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash

from account_db import allow_attempt, get_db, init_db, write_transaction
from account_mail import init_mail, send_mail


LINK_LIFETIME = 30 * 60
MIN_PASSWORD_LENGTH = 15
MAX_PASSWORD_LENGTH = 128
EMAIL_REQUEST_MESSAGE = "If the address is eligible, you’ll receive an email with a link shortly."


def create_app(test_config=None):
    app = Flask(__name__, instance_relative_config=True)
    app.config.from_mapping(
        SECRET_KEY=os.environ.get("SECRET_KEY"),
        DATABASE=os.environ.get("DATABASE_PATH", str(Path(app.instance_path) / "accounts.sqlite3")),
        APP_BASE_URL=os.environ.get("APP_BASE_URL", "http://127.0.0.1:5000"),
        MAIL_MODE=os.environ.get("MAIL_MODE", "file"),
        MAIL_DIRECTORY=str(Path(app.instance_path) / "mail"),
        MAIL_FROM=os.environ.get("MAIL_FROM", "accounts@example.test"),
        SMTP_HOST=os.environ.get("SMTP_HOST"),
        SMTP_PORT=os.environ.get("SMTP_PORT"),
        SMTP_USERNAME=os.environ.get("SMTP_USERNAME"),
        SMTP_PASSWORD=os.environ.get("SMTP_PASSWORD"),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        PERMANENT_SESSION_LIFETIME=timedelta(hours=12),
        MAX_CONTENT_LENGTH=16 * 1024,
    )
    if test_config:
        app.config.update(test_config)
    if len(app.config["SECRET_KEY"] or "") < 32:
        raise RuntimeError("Set SECRET_KEY to a random value of at least 32 characters.")

    origin = urlsplit(app.config["APP_BASE_URL"])
    loopback = origin.hostname in {"localhost", "127.0.0.1", "::1"}
    if (
        origin.scheme not in {"http", "https"}
        or not origin.hostname
        or (origin.scheme == "http" and not loopback)
        or origin.username is not None
        or origin.path not in {"", "/"}
        or origin.query
        or origin.fragment
    ):
        raise RuntimeError("Set APP_BASE_URL to the application origin. Use HTTPS outside localhost.")
    app.config["APP_BASE_URL"] = app.config["APP_BASE_URL"].rstrip("/")
    app.config["SESSION_COOKIE_SECURE"] = origin.scheme == "https"
    app.config["TRUSTED_HOSTS"] = ["localhost", "127.0.0.1", "[::1]"] if loopback else [origin.hostname]

    mail_mode = app.config["MAIL_MODE"]
    if mail_mode not in {"file", "starttls", "ssl"} or (mail_mode == "file" and not loopback):
        raise RuntimeError("Use MAIL_MODE=starttls or ssl outside localhost.")
    if mail_mode != "file":
        if not app.config["SMTP_HOST"] or app.config["MAIL_FROM"].endswith("@example.test"):
            raise RuntimeError("Set SMTP_HOST and MAIL_FROM for SMTP delivery.")
        if app.config["SMTP_USERNAME"] and not app.config["SMTP_PASSWORD"]:
            raise RuntimeError("Set SMTP_PASSWORD when using SMTP_USERNAME.")
        app.config["SMTP_PORT"] = int(app.config["SMTP_PORT"] or (465 if mail_mode == "ssl" else 587))

    Path(app.config["DATABASE"]).parent.mkdir(parents=True, exist_ok=True)
    init_db(app)
    init_mail(app)
    app.extensions["dummy_password_hash"] = generate_password_hash(secrets.token_urlsafe(32))
    app.register_blueprint(accounts)
    app.jinja_env.globals["csrf_token"] = csrf_token
    app.jinja_env.globals["min_password_length"] = MIN_PASSWORD_LENGTH
    return app


accounts = Blueprint("accounts", __name__)


def csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


@accounts.before_app_request
def load_user():
    if request.method == "POST":
        expected = session.get("csrf_token", "").encode()
        supplied = request.form.get("csrf_token", "").encode()
        if not expected or not hmac.compare_digest(expected, supplied):
            abort(400, "This form expired. Reload the page and try again.")

    g.user = None
    if "user_id" in session:
        user = get_db().execute("SELECT * FROM users WHERE id = ?", (session["user_id"],)).fetchone()
        if user and user["session_version"] == session.get("session_version"):
            g.user = user
        else:
            session.pop("user_id", None)
            session.pop("session_version", None)


@accounts.after_app_request
def account_headers(response):
    if request.endpoint != "static":
        response.headers["Cache-Control"] = "no-store"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
        )
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    return response


def normalize_email(value):
    try:
        return validate_email(
            value.strip(), check_deliverability=False, allow_smtputf8=False
        ).ascii_email
    except EmailNotValidError:
        return None


def find_user(email):
    return get_db().execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def client_address():
    return request.remote_addr or "unknown"


def password_errors():
    password = request.form.get("password", "")
    if not MIN_PASSWORD_LENGTH <= len(password) <= MAX_PASSWORD_LENGTH:
        return f"Use a password between {MIN_PASSWORD_LENGTH} and {MAX_PASSWORD_LENGTH} characters."
    if password != request.form.get("confirm_password"):
        return "The passwords do not match."
    return None


def send_link(purpose, email, user=None):
    raw_token = secrets.token_urlsafe(32)
    now = int(time.time())
    with write_transaction() as db:
        db.execute("DELETE FROM account_tokens WHERE expires_at <= ?", (now,))
        if user:
            current = db.execute(
                "SELECT session_version FROM users WHERE id = ?", (user["id"],)
            ).fetchone()
            if not current or current["session_version"] != user["session_version"]:
                return
        db.execute(
            "INSERT INTO account_tokens VALUES (?, ?, ?, ?, ?)",
            (digest(raw_token), purpose, user["id"] if user else None, email, now + LINK_LIFETIME),
        )

    endpoint, subject, instruction = {
        "register": (".confirm_registration", "Finish creating your account", "Set your password"),
        "password": (".confirm_password", "Reset your password", "Choose a new password"),
        "email": (".confirm_email", "Confirm your new email address", "Confirm your email address"),
    }[purpose]
    link = current_app.config["APP_BASE_URL"] + url_for(endpoint, token=raw_token)
    send_mail(
        email, subject,
        f"{instruction} using this link:\n\n{link}\n\n"
        "The link expires in 30 minutes. If you did not request this, you can ignore this email.",
    )


def email_request(purpose, title, description):
    if request.method == "POST":
        email = normalize_email(request.form.get("email", ""))
        if (
            allow_attempt(f"{purpose}-request-ip", client_address(), 30)
            and email
            and allow_attempt(f"{purpose}-request-email", digest(email), 3)
        ):
            user = find_user(email)
            if (purpose == "register" and not user) or (purpose == "password" and user):
                send_link(purpose, email, user)
        flash(EMAIL_REQUEST_MESSAGE)
        return redirect(url_for(request.endpoint), code=303)
    return render_template("email_request.html", title=title, description=description)


@accounts.get("/")
def index():
    return render_template("index.html")


@accounts.route("/register", methods=["GET", "POST"])
def register():
    return email_request("register", "Create an account", "We’ll email you a link to set your password.")


@accounts.route("/login", methods=["GET", "POST"])
def login():
    if g.user:
        return redirect(url_for(".user"))
    if request.method == "POST":
        email = normalize_email(request.form.get("email", ""))
        password = request.form.get("password", "")
        if not allow_attempt("login-ip", client_address(), 30) or not allow_attempt(
            "login-email", digest(email or ""), 15
        ):
            return render_template("login.html", error="Too many attempts. Try again later."), 429
        user = find_user(email)
        password_hash = user["password_hash"] if user else current_app.extensions["dummy_password_hash"]
        if len(password) <= MAX_PASSWORD_LENGTH and check_password_hash(password_hash, password) and user:
            session.clear()
            session.permanent = True
            session["user_id"] = user["id"]
            session["session_version"] = user["session_version"]
            return redirect(url_for(".user"), code=303)
        return render_template("login.html", error="The email address or password is incorrect."), 400
    return render_template("login.html")


@accounts.post("/logout")
def logout():
    session.clear()
    return redirect(url_for(".index"), code=303)


@accounts.get("/user")
def user():
    if not g.user:
        return redirect(url_for(".login"))
    return render_template("user.html")


@accounts.route("/user/update-email", methods=["GET", "POST"])
def update_mail():
    if not g.user:
        return redirect(url_for(".login"))
    if request.method == "POST":
        email = normalize_email(request.form.get("email", ""))
        password = request.form.get("current_password", "")
        if not allow_attempt("change-email", str(g.user["id"]), 5):
            return render_template("update_email.html", error="Too many attempts. Try again later."), 429
        if len(password) > MAX_PASSWORD_LENGTH or not check_password_hash(g.user["password_hash"], password):
            return render_template("update_email.html", error="Your current password is incorrect."), 400
        if not email or email == g.user["email"]:
            return render_template("update_email.html", error="Enter a different, valid email address."), 400
        if allow_attempt("new-email", digest(email), 3) and not find_user(email):
            send_link("email", email, g.user)
        flash(EMAIL_REQUEST_MESSAGE)
        return redirect(url_for(".user"), code=303)
    return render_template("update_email.html")


@accounts.route("/user/reset-password", methods=["GET", "POST"])
def reset_password():
    return email_request("password", "Reset your password", "We’ll email you a link to choose a new password.")


def get_token(db, purpose, token_digest):
    return db.execute(
        "SELECT * FROM account_tokens WHERE digest = ? AND purpose = ? AND expires_at > ?",
        (token_digest, purpose, int(time.time())),
    ).fetchone()


def confirm_link(purpose, title):
    raw_token = request.form.get("token", "") if request.method == "POST" else request.args.get("token", "")
    if len(raw_token) != 43:
        return render_template("invalid_link.html"), 400
    if not allow_attempt("confirm-ip", client_address(), 60):
        abort(429)
    token_digest = digest(raw_token)
    token = get_token(get_db(), purpose, token_digest)
    if not token:
        return render_template("invalid_link.html"), 400
    if request.method == "GET":
        return render_template(
            "confirm.html", title=title, purpose=purpose, token=raw_token, email=token["email"]
        )

    password_hash = None
    if purpose != "email":
        error = password_errors()
        if error:
            return render_template(
                "confirm.html", title=title, purpose=purpose, token=raw_token, error=error
            ), 400
        password_hash = generate_password_hash(request.form["password"])

    with write_transaction() as db:
        token = get_token(db, purpose, token_digest)
        if not token:
            return render_template("invalid_link.html"), 400
        db.execute("DELETE FROM account_tokens WHERE digest = ?", (token_digest,))
        if purpose == "register":
            cursor = db.execute(
                "INSERT INTO users (email, password_hash) VALUES (?, ?) ON CONFLICT (email) DO NOTHING",
                (token["email"], password_hash),
            )
            if not cursor.rowcount:
                return render_template("invalid_link.html"), 400
            db.execute("DELETE FROM account_tokens WHERE purpose = 'register' AND email = ?", (token["email"],))
        else:
            user = db.execute("SELECT * FROM users WHERE id = ?", (token["user_id"],)).fetchone()
            if purpose == "password":
                db.execute(
                    "UPDATE users SET password_hash = ?, session_version = session_version + 1 WHERE id = ?",
                    (password_hash, user["id"]),
                )
            else:
                cursor = db.execute(
                    """
                    UPDATE users SET email = ?, session_version = session_version + 1
                    WHERE id = ? AND NOT EXISTS (SELECT 1 FROM users WHERE email = ?)
                    """,
                    (token["email"], user["id"], token["email"]),
                )
                if not cursor.rowcount:
                    return render_template("invalid_link.html"), 400
                db.execute(
                    "DELETE FROM account_tokens WHERE purpose = 'register' AND email = ?",
                    (token["email"],),
                )
            db.execute("DELETE FROM account_tokens WHERE user_id = ?", (user["id"],))

    if purpose == "register":
        flash("Your account is ready. Sign in with your new password.")
    else:
        if g.user and g.user["id"] == user["id"]:
            session.clear()
        if purpose == "password":
            send_mail(user["email"], "Your password was reset", "Your account password has been reset.")
            flash("Your password was reset. Sign in with your new password.")
        else:
            send_mail(user["email"], "Your account email changed", "Your account email address has changed.")
            flash("Your email address was changed. Sign in with your new email.")
    return redirect(url_for(".login"), code=303)


@accounts.route("/register/confirm", methods=["GET", "POST"])
def confirm_registration():
    return confirm_link("register", "Set your password")


@accounts.route("/user/reset-password/confirm", methods=["GET", "POST"])
def confirm_password():
    return confirm_link("password", "Choose a new password")


@accounts.route("/user/update-email/confirm", methods=["GET", "POST"])
def confirm_email():
    return confirm_link("email", "Confirm your new email address")


if __name__ == "__main__":
    create_app().run()

