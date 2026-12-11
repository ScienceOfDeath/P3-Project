import hashlib
import ipaddress
import os
import secrets
import smtplib
import sqlite3
import ssl
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from email.message import EmailMessage
from functools import wraps
from pathlib import Path
from threading import BoundedSemaphore
from urllib.parse import urlsplit

from email_validator import EmailNotValidError, validate_email
from flask import (
    Blueprint, Flask, abort, current_app, flash, g, redirect, render_template,
    request, session, url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash

accounts = Blueprint("accounts", __name__)
DUMMY_PASSWORD_HASH = generate_password_hash(secrets.token_urlsafe())
TOKEN_LIFETIMES = {"signup": 3600, "email": 1800, "password": 1800}


def create_app(config=None):
    app = Flask(__name__, instance_relative_config=True)
    app.config.from_mapping(
        DATABASE=str(Path(app.instance_path) / "accounts.sqlite3"),
        PUBLIC_URL="http://127.0.0.1:5000",
        MAX_CONTENT_LENGTH=16 * 1024,
        PERMANENT_SESSION_LIFETIME=timedelta(hours=12),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        MAIL_MODE="smtp",
        SMTP_PORT=587,
    )
    app.config.from_prefixed_env()
    for key in ("SECRET_KEY", "SMTP_USERNAME", "SMTP_PASSWORD"):
        if f"FLASK_{key}" in os.environ:
            app.config[key] = os.environ[f"FLASK_{key}"]
    if config:
        app.config.update(config)
    if not app.secret_key:
        raise RuntimeError("Set FLASK_SECRET_KEY to a randomly generated secret.")
    public_url = urlsplit(app.config["PUBLIC_URL"])
    loopback = public_url.hostname in {"127.0.0.1", "localhost", "::1"}
    if (
        not public_url.hostname or public_url.username is not None
        or public_url.query or public_url.fragment or public_url.path not in {"", "/"}
        or (public_url.scheme != "https" and not (public_url.scheme == "http" and loopback))
    ):
        raise RuntimeError("Set FLASK_PUBLIC_URL to the application's HTTPS origin.")
    app.config["SESSION_COOKIE_SECURE"] = public_url.scheme == "https"
    mode = app.config["MAIL_MODE"]
    if mode == "console":
        if not loopback:
            raise RuntimeError("Console email delivery is restricted to local development.")
    elif mode == "smtp":
        if not app.config.get("SMTP_HOST") or not app.config.get("SMTP_FROM"):
            raise RuntimeError("Set FLASK_SMTP_HOST and FLASK_SMTP_FROM for email delivery.")
        if bool(app.config.get("SMTP_USERNAME")) != bool(app.config.get("SMTP_PASSWORD")):
            raise RuntimeError("Set both FLASK_SMTP_USERNAME and FLASK_SMTP_PASSWORD.")
        app.extensions["mail_executor"] = ThreadPoolExecutor(max_workers=2)
        app.extensions["mail_slots"] = BoundedSemaphore(20)
    else:
        raise RuntimeError("Set FLASK_MAIL_MODE to smtp or console.")

    Path(app.config["DATABASE"]).parent.mkdir(parents=True, exist_ok=True)
    app.teardown_appcontext(close_db)
    with app.app_context():
        get_db().executescript(Path(app.root_path, "schema.sql").read_text(encoding="utf-8"))
    app.register_blueprint(accounts)
    return app


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(current_app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


def close_db(error):
    db = g.pop("db", None)
    if db is not None:
        db.close()


@accounts.before_request
def load_account():
    g.account = None
    if request.method == "POST":
        expected = session.get("csrf_token", "")
        submitted = request.form.get("csrf_token", "")
        if not expected or not secrets.compare_digest(expected.encode(), submitted.encode()):
            abort(400, "This form has expired. Reload the page and try again.")
    if "user_id" in session:
        g.account = get_db().execute(
            "SELECT * FROM users WHERE id = ? AND session_version = ?",
            (session["user_id"], session.get("session_version")),
        ).fetchone()
        if g.account is None:
            session.pop("user_id", None)
            session.pop("session_version", None)


@accounts.after_request
def protect_account_pages(response):
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


@accounts.app_context_processor
def form_helpers():
    def csrf_token():
        if "csrf_token" not in session:
            session["csrf_token"] = secrets.token_urlsafe()
        return session["csrf_token"]

    return {"csrf_token": csrf_token}


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.account is None:
            return redirect(url_for("accounts.login"))
        return view(*args, **kwargs)

    return wrapped


def sign_in(user_id, session_version):
    session.clear()
    session.permanent = True
    session["user_id"] = user_id
    session["session_version"] = session_version


def submitted_email():
    try:
        return validate_email(
            request.form.get("email", "").strip(),
            check_deliverability=False,
            allow_smtputf8=False,
        ).ascii_email.casefold()
    except EmailNotValidError:
        return None


def new_password():
    password = request.form.get("password", "")
    if not 15 <= len(password) <= 128:
        flash("Use a password between 15 and 128 characters.", "error")
    elif password != request.form.get("confirm_password"):
        flash("The passwords do not match.", "error")
    else:
        return password
    return None


def throttle(action, limit, period=900):
    address = ipaddress.ip_address(request.remote_addr or "127.0.0.1")
    network = str(address)
    if address.version == 6:
        network = str(ipaddress.ip_network(f"{address}/64", strict=False))
    now = int(time.time())
    window = now // period
    with get_db() as db:
        db.execute("DELETE FROM request_limits WHERE expires_at <= ?", (now,))
        row = db.execute(
            """
            INSERT INTO request_limits (action, network, window, attempts, expires_at)
            VALUES (?, ?, ?, 1, ?)
            ON CONFLICT (action, network, window) DO UPDATE SET attempts = attempts + 1
            RETURNING attempts
            """,
            (action, network, window, (window + 1) * period),
        ).fetchone()
    if row["attempts"] > limit:
        response = current_app.make_response(
            (render_template("rate-limit.html"), 429)
        )
        response.headers["Retry-After"] = str((window + 1) * period - now)
        abort(response)


def token_digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def issue_token(db, purpose, email, account=None):
    now = int(time.time())
    db.execute("DELETE FROM account_tokens WHERE expires_at <= ?", (now,))
    if db.execute(
        "SELECT 1 FROM account_tokens WHERE purpose = ? AND email = ? AND created_at > ?",
        (purpose, email, now - 60),
    ).fetchone():
        return None

    if purpose == "email":
        db.execute(
            "DELETE FROM account_tokens WHERE user_id = ? AND purpose = 'email'",
            (account["id"],),
        )
    token = secrets.token_urlsafe(32)
    db.execute(
        """
        INSERT INTO account_tokens (digest, purpose, email, user_id, created_at, expires_at)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (
            token_digest(token), purpose, email, account["id"] if account else None,
            now, now + TOKEN_LIFETIMES[purpose],
        ),
    )
    return token


def send_mail(recipient, subject, body):
    config = current_app.config
    if config["MAIL_MODE"] == "console":
        print(f"To: {recipient}\nSubject: {subject}\n\n{body}", flush=True)
        return True

    message = EmailMessage()
    message["From"] = config["SMTP_FROM"]
    message["To"] = recipient
    message["Subject"] = subject
    message.set_content(body)
    try:
        with smtplib.SMTP(config["SMTP_HOST"], config["SMTP_PORT"], timeout=5) as smtp:
            smtp.starttls(context=ssl.create_default_context())
            if config.get("SMTP_USERNAME"):
                smtp.login(config["SMTP_USERNAME"], config["SMTP_PASSWORD"])
            smtp.send_message(message)
    except (OSError, smtplib.SMTPException):
        current_app.logger.error("Account email delivery failed.")
        return False
    return True


def account_link(purpose, token):
    return current_app.config["PUBLIC_URL"].rstrip("/") + url_for(
        "accounts.confirm", purpose=purpose, token=token,
    )


def send_account_link(purpose, email, token, link):
    subject = {
        "signup": "Create your account",
        "email": "Confirm your new email address",
        "password": "Reset your password",
    }[purpose]
    minutes = TOKEN_LIFETIMES[purpose] // 60
    if send_mail(email, subject, f"{subject}:\n\n{link}\n\nThis link expires in {minutes} minutes."):
        return True
    with get_db() as db:
        db.execute("DELETE FROM account_tokens WHERE digest = ?", (token_digest(token),))
    return False


def send_public_link(purpose, email, token):
    app = current_app._get_current_object()
    link = account_link(purpose, token) if token else None
    if app.config["MAIL_MODE"] == "console":
        if token:
            send_account_link(purpose, email, token, link)
        return

    slots = app.extensions["mail_slots"]
    if not slots.acquire(blocking=False):
        if token:
            with get_db() as db:
                db.execute("DELETE FROM account_tokens WHERE digest = ?", (token_digest(token),))
        return

    def deliver():
        try:
            if token:
                with app.app_context():
                    send_account_link(purpose, email, token, link)
        finally:
            slots.release()

    app.extensions["mail_executor"].submit(deliver)


def find_token(db, purpose, token):
    return db.execute(
        "SELECT * FROM account_tokens WHERE digest = ? AND purpose = ? AND expires_at > ?",
        (token_digest(token), purpose, int(time.time())),
    ).fetchone()


def account_is_current(db):
    return db.execute(
        "SELECT 1 FROM users WHERE id = ? AND session_version = ?",
        (g.account["id"], g.account["session_version"]),
    ).fetchone() is not None


def change_password(db, user_id, password_hash):
    db.execute(
        "UPDATE users SET password_hash = ?, session_version = session_version + 1 WHERE id = ?",
        (password_hash, user_id),
    )
    db.execute("DELETE FROM account_tokens WHERE user_id = ?", (user_id,))


@accounts.get("/")
def index():
    return render_template("index.html")


@accounts.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        throttle("login", 20)
        email = submitted_email()
        password = request.form.get("password", "")
        account = get_db().execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
        password_hash = account["password_hash"] if account else DUMMY_PASSWORD_HASH
        if len(password) <= 128 and check_password_hash(password_hash, password) and account:
            sign_in(account["id"], account["session_version"])
            return redirect(url_for("accounts.user"))
        flash("The email or password is incorrect.", "error")
    return render_template("login.html")


@accounts.post("/logout")
def logout():
    session.clear()
    return redirect(url_for("accounts.index"))


@accounts.route("/register", methods=["GET", "POST"])
def register():
    return email_request("signup")


@accounts.route("/forgot-password", methods=["GET", "POST"])
def forgot_password():
    return email_request("password")


def email_request(purpose):
    if request.method == "POST":
        throttle("email-request", 10)
        email = submitted_email()
        if email is None:
            flash("Enter a valid email address.", "error")
            return render_template("email-request.html", purpose=purpose), 400

        token = None
        with get_db() as db:
            db.execute("BEGIN IMMEDIATE")
            account = db.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
            if (purpose == "signup" and account is None) or (purpose == "password" and account):
                token = issue_token(db, purpose, email, account)
        send_public_link(purpose, email, token)
        flash("If this address is eligible, you will receive an email with a link.")
        return redirect(url_for("accounts.login"))
    return render_template("email-request.html", purpose=purpose)


@accounts.get("/user")
@login_required
def user():
    return render_template("user.html")


@accounts.post("/user/update-email")
@login_required
def update_mail():
    throttle("account-change", 15)
    email = submitted_email()
    password = request.form.get("current_password", "")
    if email is None:
        flash("Enter a valid new email address.", "error")
    elif email == g.account["email"]:
        flash("That is already your account email.", "error")
    elif len(password) > 128 or not check_password_hash(g.account["password_hash"], password):
        flash("The current password is incorrect.", "error")
    else:
        with get_db() as db:
            db.execute("BEGIN IMMEDIATE")
            if not account_is_current(db):
                return redirect(url_for("accounts.login"))
            if db.execute("SELECT 1 FROM users WHERE email = ?", (email,)).fetchone():
                flash("That email address is already in use.", "error")
                return redirect(url_for("accounts.user"))
            token = issue_token(db, "email", email, g.account)
        if token is None:
            flash("A link was sent recently. Check your new inbox or try again in a minute.")
        elif send_account_link("email", email, token, account_link("email", token)):
            flash("Check your new inbox to confirm the email change.")
        else:
            flash("The confirmation email could not be sent. Try again.", "error")
    return redirect(url_for("accounts.user"))


@accounts.post("/user/reset-password")
@login_required
def reset_password():
    throttle("account-change", 15)
    current_password = request.form.get("current_password", "")
    if len(current_password) > 128 or not check_password_hash(
        g.account["password_hash"], current_password,
    ):
        flash("The current password is incorrect.", "error")
        return redirect(url_for("accounts.user"))

    password = new_password()
    if password is None:
        return redirect(url_for("accounts.user"))
    password_hash = generate_password_hash(password)
    with get_db() as db:
        db.execute("BEGIN IMMEDIATE")
        if not account_is_current(db):
            return redirect(url_for("accounts.login"))
        change_password(db, g.account["id"], password_hash)
    sign_in(g.account["id"], g.account["session_version"] + 1)
    send_mail(g.account["email"], "Your password changed", "Your account password was changed.")
    flash("Your password was changed. Other sessions were signed out.")
    return redirect(url_for("accounts.user"))


@accounts.route("/account/confirm/<purpose>/<token>", methods=["GET", "POST"])
def confirm(purpose, token):
    if purpose not in TOKEN_LIFETIMES or len(token) != 43:
        abort(404)
    if request.method == "POST":
        throttle("confirm", 20)

    db = get_db()
    link = find_token(db, purpose, token)
    if link is None:
        return render_template("confirm.html", purpose=purpose, invalid=True), 400
    if purpose == "email" and (g.account is None or g.account["id"] != link["user_id"]):
        return render_template("confirm.html", purpose=purpose, sign_in_required=True), 403
    if request.method == "GET":
        return render_template("confirm.html", purpose=purpose, email=link["email"])

    password_hash = None
    if purpose != "email":
        password = new_password()
        if password is None:
            return render_template("confirm.html", purpose=purpose, email=link["email"]), 400
        password_hash = generate_password_hash(password)

    with db:
        db.execute("BEGIN IMMEDIATE")
        link = find_token(db, purpose, token)
        if link is None:
            return render_template("confirm.html", purpose=purpose, invalid=True), 400
        if purpose in {"email", "signup"} and db.execute(
            "SELECT 1 FROM users WHERE email = ?", (link["email"],),
        ).fetchone():
            db.execute("DELETE FROM account_tokens WHERE digest = ?", (link["digest"],))
            flash("That email address is already in use.", "error")
            return redirect(url_for("accounts.user" if purpose == "email" else "accounts.login"))

        if purpose == "signup":
            db.execute("INSERT INTO users (email, password_hash) VALUES (?, ?)",
                       (link["email"], password_hash))
            db.execute("DELETE FROM account_tokens WHERE email = ? AND purpose = 'signup'",
                       (link["email"],))
        elif purpose == "password":
            change_password(db, link["user_id"], password_hash)
        else:
            if not account_is_current(db):
                return redirect(url_for("accounts.login"))
            db.execute(
                "UPDATE users SET email = ?, session_version = session_version + 1 WHERE id = ?",
                (link["email"], link["user_id"]),
            )
            db.execute("DELETE FROM account_tokens WHERE user_id = ?", (link["user_id"],))
            db.execute("DELETE FROM account_tokens WHERE email = ? AND purpose = 'signup'",
                       (link["email"],))

    if purpose == "email":
        sign_in(g.account["id"], g.account["session_version"] + 1)
        send_mail(g.account["email"], "Your account email changed",
                  "The email address for your account was changed.")
        flash("Your email address was changed. Other sessions were signed out.")
        return redirect(url_for("accounts.user"))
    if purpose == "password":
        if session.get("user_id") == link["user_id"]:
            session.clear()
        send_mail(link["email"], "Your password changed", "Your account password was changed.")
        flash("Your password was reset. Sign in with your new password.")
    else:
        flash("Your account was created. You can now sign in.")
    return redirect(url_for("accounts.login"))


if __name__ == "__main__":
    create_app().run()
