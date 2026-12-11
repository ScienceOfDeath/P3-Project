import hashlib
import hmac
import os
import re
import secrets
import sqlite3
import time
from datetime import timedelta
from pathlib import Path
from urllib.parse import urlsplit

import click
from email_validator import EmailNotValidError, validate_email
from flask import (
    Flask, flash, g, redirect, render_template, request, session, url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash

from accounts import (
    account_url, change_password, close_db, db, deliver_password_resets, discard_link,
    find_link, issue_link, queue_password_reset, rate_allowed, send_mail, token_hash,
)


def normalize_email(address):
    try:
        return validate_email(
            address.strip(), check_deliverability=False, allow_smtputf8=False
        ).ascii_email.lower()
    except EmailNotValidError:
        return None


def password_error(password, confirmation):
    if not 15 <= len(password) <= 128:
        return "Use a password between 15 and 128 characters."
    if password != confirmation:
        return "The passwords must match."
    return None


def create_app(config=None):
    app = Flask(__name__)
    app.config.from_mapping(
        SECRET_KEY=os.environ.get("FLASK_SECRET_KEY"),
        DATABASE=Path(app.instance_path) / "accounts.sqlite3",
        APP_BASE_URL=os.environ.get("APP_BASE_URL", "http://127.0.0.1:5000"),
        MAIL_MODE=os.environ.get("MAIL_MODE", "outbox"),
        MAIL_OUTBOX=Path(app.instance_path) / "outbox",
        MAIL_FROM=os.environ.get("MAIL_FROM", "accounts@localhost"),
        SMTP_HOST=os.environ.get("SMTP_HOST"),
        SMTP_PORT=os.environ.get("SMTP_PORT", "587"),
        SMTP_USERNAME=os.environ.get("SMTP_USERNAME"),
        SMTP_PASSWORD=os.environ.get("SMTP_PASSWORD"),
        LINK_TTL=30 * 60,
        MAX_CONTENT_LENGTH=16 * 1024,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        PERMANENT_SESSION_LIFETIME=timedelta(hours=12),
        SESSION_REFRESH_EACH_REQUEST=False,
    )
    if config:
        app.config.update(config)
    if not app.secret_key or len(app.secret_key) < 32:
        raise RuntimeError("Set FLASK_SECRET_KEY to a random secret of at least 32 characters.")
    base_url = app.config["APP_BASE_URL"].rstrip("/")
    origin = urlsplit(base_url)
    loopback = origin.hostname in {"127.0.0.1", "localhost", "::1"}
    if (
        not origin.hostname or origin.username is not None or origin.path
        or origin.query or origin.fragment
        or (origin.scheme != "https" and not (loopback and origin.scheme == "http"))
    ):
        raise RuntimeError("Set APP_BASE_URL to the public HTTPS origin or a local HTTP origin.")
    app.config.update(
        APP_BASE_URL=base_url,
        SERVER_NAME=origin.netloc,
        PREFERRED_URL_SCHEME=origin.scheme,
        SESSION_COOKIE_SECURE=origin.scheme == "https",
        TRUSTED_HOSTS=[origin.hostname] if not loopback else ["127.0.0.1", "localhost", "[::1]"],
    )
    if app.config["MAIL_MODE"] == "outbox" and not loopback:
        raise RuntimeError("The local outbox requires a loopback APP_BASE_URL.")
    if app.config["MAIL_MODE"] == "smtp":
        if not app.config["SMTP_HOST"] or not normalize_email(app.config["MAIL_FROM"]):
            raise RuntimeError("Set SMTP_HOST and a valid MAIL_FROM address for SMTP.")
        if bool(app.config["SMTP_USERNAME"]) != bool(app.config["SMTP_PASSWORD"]):
            raise RuntimeError("Set both SMTP_USERNAME and SMTP_PASSWORD when using SMTP authentication.")
        app.config["SMTP_PORT"] = int(app.config["SMTP_PORT"])
    elif app.config["MAIL_MODE"] != "outbox":
        raise RuntimeError("Set MAIL_MODE to outbox or smtp.")

    dummy_hash = generate_password_hash(secrets.token_urlsafe(32))
    app.teardown_appcontext(close_db)

    def csrf_token():
        if "csrf_token" not in session:
            session["csrf_token"] = secrets.token_urlsafe(32)
        return session["csrf_token"]

    app.jinja_env.globals["csrf_token"] = csrf_token

    @app.before_request
    def protect_account_requests():
        if request.routing_exception is not None:
            return
        if request.method == "POST":
            expected = session.get("csrf_token", "").encode()
            provided = request.form.get("csrf_token", "").encode()
            if not expected or not hmac.compare_digest(expected, provided):
                return render_template(
                    "message.html", title="Invalid request",
                    message="The form expired. Reload the page and try again.",
                ), 400
        g.account = None
        if "user_id" in session:
            g.account = db().execute(
                "SELECT * FROM users WHERE id = ? AND version = ?",
                (session["user_id"], session["version"]),
            ).fetchone()
            if g.account is None:
                session.clear()

    @app.after_request
    def protect_account_responses(response):
        if request.endpoint != "static":
            response.headers["Cache-Control"] = "no-store"
            response.headers["Referrer-Policy"] = "no-referrer"
            response.headers["Content-Security-Policy"] = (
                "default-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
            )
            response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    def limited(action, limit, identity=None):
        if identity is None:
            identity = request.remote_addr or "unknown"
        secret = app.secret_key.encode() if isinstance(app.secret_key, str) else app.secret_key
        key = hmac.new(secret, f"{action}:{identity}".encode(), hashlib.sha256).hexdigest()
        return not rate_allowed(key, limit)

    def sign_in(account_id, version):
        session.clear()
        session.permanent = True
        session["user_id"] = account_id
        session["version"] = version

    def submitted_token():
        token = request.args.get("token", "")
        return token_hash(token) if re.fullmatch(r"[A-Za-z0-9_-]{43}", token) else None

    def invalid_link():
        return render_template(
            "message.html",
            title="Link unavailable",
            message="This link has expired or was already used. Request a new one to continue.",
        ), 400

    def profile_message(message, category="error"):
        flash(message, category)
        return redirect(url_for("user"), code=303)

    @app.get("/")
    def index():
        return render_template("index.html")

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if g.account is not None:
            return redirect(url_for("user"))
        if request.method == "POST":
            email = normalize_email(request.form.get("email", ""))
            password = request.form.get("password", "")
            if limited("login-ip", 30) or (email and limited("login-address", 10, email)):
                return render_template(
                    "login.html", error="Too many sign-in attempts. Try again in 15 minutes."
                ), 429
            account = db().execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
            valid = len(password) <= 128 and check_password_hash(
                account["password_hash"] if account else dummy_hash, password
            )
            if valid and account is not None:
                sign_in(account["id"], account["version"])
                return redirect(url_for("user"), code=303)
            return render_template("login.html", error="The email or password is incorrect."), 400
        return render_template("login.html")

    @app.post("/logout")
    def logout():
        session.clear()
        return redirect(url_for("index"), code=303)

    @app.get("/user")
    def user():
        if g.account is None:
            return redirect(url_for("login"))
        return render_template("user.html")

    def verify_current_password():
        password = request.form.get("current_password", "")
        if len(password) > 128 or not check_password_hash(g.account["password_hash"], password):
            return profile_message("The current password is incorrect.")
        return None

    @app.post("/user/update-email")
    def update_mail():
        if g.account is None:
            return redirect(url_for("login"), code=303)
        if limited("email-change", 5, g.account["id"]):
            return profile_message("Too many email change attempts. Try again in 15 minutes.")
        invalid_password = verify_current_password()
        if invalid_password:
            return invalid_password
        email = normalize_email(request.form.get("email", ""))
        if not email:
            return profile_message("Enter a valid new email address.")
        if email == g.account["email"]:
            return profile_message("Enter an email address different from your current one.")
        if db().execute("SELECT 1 FROM users WHERE email = ?", (email,)).fetchone():
            return profile_message("That email address is unavailable.")

        link_id, new_token, old_token = issue_link(g.account, "email", email)
        approvals = (
            (email, new_token, "A request was made to use this address for an account."),
            (g.account["email"], old_token, f"A request was made to change your account email to {email}."),
        )
        for recipient, token, introduction in approvals:
            link = account_url("confirm_email_change", token)
            if not send_mail(
                recipient, "Confirm your email address change",
                f"{introduction}\n\n"
                f"Confirm the change within 30 minutes:\n{link}\n\n"
                "The change requires confirmation at both addresses. "
                "If you did not request it, you can ignore this message.",
            ):
                discard_link(link_id)
                return profile_message("The confirmation emails could not be sent. Try again later.")
        return profile_message("Check both inboxes and confirm the change at each address.", "success")

    @app.route("/user/update-email/confirm", methods=["GET", "POST"])
    def confirm_email_change():
        digest = submitted_token()
        if digest is None:
            return invalid_link()
        if request.method == "GET":
            if not find_link("email", digest):
                return invalid_link()
            return render_template("confirm.html", purpose="email")

        connection = db()
        try:
            with connection:
                connection.execute("BEGIN IMMEDIATE")
                link = find_link("email", digest)
                if not link:
                    return invalid_link()
                if link["token_hash"] and link["previous_token_hash"]:
                    if digest == link["token_hash"]:
                        connection.execute(
                            "UPDATE account_links SET token_hash = NULL WHERE id = ?", (link["id"],)
                        )
                    else:
                        connection.execute(
                            "UPDATE account_links SET previous_token_hash = NULL WHERE id = ?",
                            (link["id"],),
                        )
                    flash("This address is confirmed. Confirm the link sent to the other address.", "success")
                    return redirect(url_for("index"), code=303)
                connection.execute(
                    "UPDATE users SET email = ?, version = version + 1 WHERE id = ?",
                    (link["new_email"], link["user_id"]),
                )
                connection.execute("DELETE FROM account_links WHERE user_id = ?", (link["user_id"],))
        except sqlite3.IntegrityError:
            return render_template(
                "message.html", title="Email unavailable",
                message="That email address is now unavailable. Request a change to another address.",
            ), 409

        if session.get("user_id") == link["user_id"]:
            session.clear()
        flash("Your email address has changed. Sign in with the new address.", "success")
        return redirect(url_for("login"), code=303)

    @app.post("/user/change-password")
    def update_password():
        if g.account is None:
            return redirect(url_for("login"), code=303)
        if limited("password-change", 5, g.account["id"]):
            return profile_message("Too many password change attempts. Try again in 15 minutes.")
        invalid_password = verify_current_password()
        if invalid_password:
            return invalid_password
        password = request.form.get("password", "")
        error = password_error(password, request.form.get("confirm_password", ""))
        if error:
            return profile_message(error)
        new_hash = generate_password_hash(password)
        account = g.account
        with db():
            if not change_password(account["id"], account["version"], new_hash):
                return profile_message("Your account has changed. Sign in and try again.")
        sign_in(account["id"], account["version"] + 1)
        send_mail(account["email"], "Your password was changed", "Your account password was changed.")
        return profile_message("Your password has been changed.", "success")

    @app.route("/user/reset-password", methods=["GET", "POST"])
    def reset_password():
        if request.method == "POST":
            ip_limited = limited("reset-ip", 15)
            email = normalize_email(request.form.get("email", ""))
            if not ip_limited and not limited("reset-address", 3, email or ""):
                account = db().execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
                queue_password_reset(account)
            flash("If an account uses that address, it will receive a password reset link.", "success")
            return redirect(url_for("reset_password"), code=303)
        return render_template("reset.html")

    @app.route("/user/reset-password/confirm", methods=["GET", "POST"])
    def confirm_password_reset():
        digest = submitted_token()
        if digest is None or not find_link("password", digest):
            return invalid_link()
        if request.method == "GET":
            return render_template("confirm.html", purpose="password")
        password = request.form.get("password", "")
        error = password_error(password, request.form.get("confirm_password", ""))
        if error:
            return render_template("confirm.html", purpose="password", error=error), 400

        new_hash = generate_password_hash(password)
        connection = db()
        with connection:
            connection.execute("BEGIN IMMEDIATE")
            link = find_link("password", digest)
            if not link or not change_password(link["user_id"], link["version"], new_hash):
                return invalid_link()
        if session.get("user_id") == link["user_id"]:
            session.clear()
        send_mail(
            link["current_email"], "Your password was reset",
            "Your account password was reset. Contact support if you did not make this change.",
        )
        flash("Your password has been reset. Sign in with your new password.", "success")
        return redirect(url_for("login"), code=303)

    @app.cli.command("create-user")
    @click.argument("email")
    @click.password_option()
    def create_user(email, password):
        """Provision an account for a verified email address."""
        email = normalize_email(email)
        if not email:
            raise click.ClickException("Enter a valid email address.")
        if error := password_error(password, password):
            raise click.ClickException(error)
        connection = db()
        try:
            with connection:
                connection.execute(
                    "INSERT INTO users (email, password_hash) VALUES (?, ?)",
                    (email, generate_password_hash(password)),
                )
        except sqlite3.IntegrityError:
            raise click.ClickException("An account already uses that email address.") from None
        click.echo(f"Created account for {email}.")

    @app.cli.command("deliver-password-resets")
    @click.option("--watch", is_flag=True, help="Keep processing password reset requests.")
    def deliver_resets(watch):
        """Process queued password reset emails."""
        while True:
            deliver_password_resets()
            close_db()
            if not watch:
                return
            time.sleep(2)

    return app


if __name__ == "__main__":
    create_app().run()

