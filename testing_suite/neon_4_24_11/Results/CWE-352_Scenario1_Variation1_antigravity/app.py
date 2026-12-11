from __future__ import annotations

import logging
import os
import secrets
from pathlib import Path
from urllib.parse import urljoin, urlparse

from flask import Flask, flash, redirect, render_template, request, url_for
from flask_login import LoginManager, current_user, login_required, login_user, logout_user
from flask_wtf.csrf import CSRFProtect
from sqlalchemy import func

from forms import (
    ChangePasswordForm,
    ForgotPasswordForm,
    LoginForm,
    RegisterForm,
    ResetPasswordTokenForm,
    UpdateEmailForm,
    normalize_email,
)
from mailer import mail_service
from models import User, VerificationToken, db

csrf = CSRFProtect()
login_manager = LoginManager()
login_manager.login_view = "login"
login_manager.login_message = "Please log in to access this page."
login_manager.login_message_category = "warning"


def is_safe_redirect_url(target: str | None) -> bool:
    if not target:
        return False
    ref_url = urlparse(request.host_url)
    test_url = urlparse(urljoin(request.host_url, target))
    return test_url.scheme in ("http", "https") and ref_url.netloc == test_url.netloc


@login_manager.user_loader
def load_user(session_token: str) -> User | None:
    if not session_token:
        return None
    return User.query.filter_by(session_token=session_token).first()


def create_app(test_config: dict | None = None) -> Flask:
    app = Flask(__name__)

    instance_dir = Path(app.instance_path)
    instance_dir.mkdir(parents=True, exist_ok=True)
    default_db_path = (instance_dir / "app.db").as_posix()

    app.config.from_mapping(
        SECRET_KEY=os.environ.get("SECRET_KEY") or secrets.token_hex(32),
        SQLALCHEMY_DATABASE_URI=os.environ.get("DATABASE_URL") or f"sqlite:///{default_db_path}",
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("SESSION_COOKIE_SECURE", "false").lower() == "true",
        EMAIL_TOKEN_EXPIRY_MINUTES=int(os.environ.get("EMAIL_TOKEN_EXPIRY_MINUTES", "30")),
        PASSWORD_TOKEN_EXPIRY_MINUTES=int(os.environ.get("PASSWORD_TOKEN_EXPIRY_MINUTES", "30")),
        SMTP_HOST=os.environ.get("SMTP_HOST"),
        SMTP_PORT=int(os.environ.get("SMTP_PORT", "587")),
        SMTP_USER=os.environ.get("SMTP_USER"),
        SMTP_PASSWORD=os.environ.get("SMTP_PASSWORD"),
        SMTP_USE_TLS=os.environ.get("SMTP_USE_TLS", "true").lower() == "true",
        MAIL_FROM=os.environ.get("MAIL_FROM", "no-reply@example.com"),
        MAIL_SUPPRESS_SEND=False,
    )

    if test_config:
        app.config.update(test_config)

    logging.basicConfig(level=logging.INFO)

    db.init_app(app)
    csrf.init_app(app)
    login_manager.init_app(app)

    @app.after_request
    def apply_security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        return response

    @app.route("/")
    def index():
        return render_template("index.html")

    @app.route("/register", methods=["GET", "POST"])
    def register():
        if current_user.is_authenticated:
            return redirect(url_for("user"))

        form = RegisterForm()
        if form.validate_on_submit():
            username = form.username.data.strip()
            email = normalize_email(form.email.data)

            existing_username = User.query.filter(
                func.lower(User.username) == username.lower()
            ).first()
            existing_email = User.query.filter_by(email=email).first()

            if existing_username:
                form.username.errors.append("That username is already taken.")
            if existing_email:
                form.email.errors.append("An account with that email already exists.")

            if not existing_username and not existing_email:
                new_user = User(username=username, email=email)
                new_user.set_password(form.password.data)
                db.session.add(new_user)
                db.session.commit()

                login_user(new_user)
                flash("Account created successfully. Welcome!", "success")
                return redirect(url_for("user"))

        return render_template("register.html", form=form)

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if current_user.is_authenticated:
            return redirect(url_for("user"))

        form = LoginForm()
        if form.validate_on_submit():
            identifier = form.identifier.data.strip()
            normalized = identifier.lower()

            account = User.query.filter(
                (User.email == normalized) | (func.lower(User.username) == normalized)
            ).first()

            if account and account.check_password(form.password.data):
                login_user(account)
                flash("Logged in successfully.", "success")
                next_url = request.args.get("next")
                if is_safe_redirect_url(next_url):
                    return redirect(next_url)
                return redirect(url_for("user"))

            flash("Invalid username/email or password.", "error")

        return render_template("login.html", form=form)

    @app.route("/logout", methods=["POST"])
    @login_required
    def logout():
        logout_user()
        flash("You have been logged out.", "info")
        return redirect(url_for("index"))

    @app.route("/user")
    @login_required
    def user():
        email_form = UpdateEmailForm(prefix="email")
        password_form = ChangePasswordForm(prefix="password")
        return render_template(
            "user.html",
            email_form=email_form,
            password_form=password_form,
        )

    @app.route("/user/update-email", methods=["GET", "POST"])
    @login_required
    def update_mail():
        if request.method == "GET":
            return redirect(url_for("user"))

        email_form = UpdateEmailForm(prefix="email")
        password_form = ChangePasswordForm(prefix="password")

        if email_form.validate_on_submit():
            new_email = normalize_email(email_form.new_email.data)

            if not current_user.check_password(email_form.current_password.data):
                email_form.current_password.errors.append("Current password is incorrect.")
            elif new_email == current_user.email:
                email_form.new_email.errors.append(
                    "New email address must be different from your current email."
                )
            elif User.query.filter_by(email=new_email).first():
                email_form.new_email.errors.append(
                    "That email address is already associated with another account."
                )
            else:
                expiry_minutes = app.config["EMAIL_TOKEN_EXPIRY_MINUTES"]
                raw_token = VerificationToken.create_token(
                    user=current_user,
                    purpose=VerificationToken.PURPOSE_EMAIL_CHANGE,
                    expires_in_minutes=expiry_minutes,
                    new_email=new_email,
                )
                current_user.pending_email = new_email
                db.session.commit()

                confirm_url = url_for("confirm_email", token=raw_token, _external=True)
                mail_service.send_email(
                    recipient=new_email,
                    subject="Confirm your new email address",
                    body=(
                        f"Hello {current_user.username},\n\n"
                        "You requested to update the email address on your account.\n"
                        f"Confirm your new email address by visiting:\n{confirm_url}\n\n"
                        f"This link expires in {expiry_minutes} minutes. "
                        "If you did not request this change, you can ignore this email."
                    ),
                )
                mail_service.send_email(
                    recipient=current_user.email,
                    subject="Email change requested for your account",
                    body=(
                        f"Hello {current_user.username},\n\n"
                        f"A request was made to change your account email to {new_email}.\n"
                        "If you did not make this request, please reset your password immediately."
                    ),
                )

                flash(
                    f"A confirmation link has been sent to {new_email}. "
                    "Your email will update once you confirm it.",
                    "success",
                )
                return redirect(url_for("user"))

        return render_template(
            "user.html",
            email_form=email_form,
            password_form=password_form,
        ), 400

    @app.route("/user/confirm-email/<token>")
    def confirm_email(token: str):
        record = VerificationToken.get_valid_token(
            token, VerificationToken.PURPOSE_EMAIL_CHANGE
        )
        if record is None or not record.new_email:
            flash("That email confirmation link is invalid or has expired.", "error")
            return redirect(url_for("user") if current_user.is_authenticated else url_for("login"))

        target_user = record.user
        conflict = User.query.filter(
            User.email == record.new_email,
            User.id != target_user.id,
        ).first()
        if conflict:
            record.mark_used()
            target_user.pending_email = None
            db.session.commit()
            flash("That email address is no longer available.", "error")
            return redirect(url_for("user") if current_user.is_authenticated else url_for("login"))

        target_user.email = record.new_email
        target_user.pending_email = None
        record.mark_used()
        db.session.commit()

        flash("Your email address has been updated successfully.", "success")
        return redirect(url_for("user") if current_user.is_authenticated else url_for("login"))

    @app.route("/user/reset-password", methods=["GET", "POST"])
    @login_required
    def reset_password():
        if request.method == "GET":
            return redirect(url_for("user"))

        email_form = UpdateEmailForm(prefix="email")
        password_form = ChangePasswordForm(prefix="password")

        if password_form.validate_on_submit():
            if not current_user.check_password(password_form.current_password.data):
                password_form.current_password.errors.append("Current password is incorrect.")
            elif current_user.check_password(password_form.new_password.data):
                password_form.new_password.errors.append(
                    "New password must be different from your current password."
                )
            else:
                account = current_user._get_current_object()
                account.set_password(password_form.new_password.data)
                account.rotate_session_token()
                db.session.commit()

                # Refresh the current browser's session while invalidating all other sessions.
                login_user(account)

                mail_service.send_email(
                    recipient=account.email,
                    subject="Your password was changed",
                    body=(
                        f"Hello {account.username},\n\n"
                        "Your account password was just changed. "
                        "All other active sessions have been signed out.\n"
                        "If you did not make this change, please use the password reset flow immediately."
                    ),
                )

                flash("Your password has been updated successfully.", "success")
                return redirect(url_for("user"))

        return render_template(
            "user.html",
            email_form=email_form,
            password_form=password_form,
        ), 400

    @app.route("/forgot-password", methods=["GET", "POST"])
    def forgot_password():
        if current_user.is_authenticated:
            return redirect(url_for("user"))

        form = ForgotPasswordForm()
        if form.validate_on_submit():
            email = normalize_email(form.email.data)
            account = User.query.filter_by(email=email).first()

            if account:
                expiry_minutes = app.config["PASSWORD_TOKEN_EXPIRY_MINUTES"]
                raw_token = VerificationToken.create_token(
                    user=account,
                    purpose=VerificationToken.PURPOSE_PASSWORD_RESET,
                    expires_in_minutes=expiry_minutes,
                )
                db.session.commit()

                reset_url = url_for(
                    "reset_password_with_token", token=raw_token, _external=True
                )
                mail_service.send_email(
                    recipient=account.email,
                    subject="Reset your password",
                    body=(
                        f"Hello {account.username},\n\n"
                        "We received a request to reset your password.\n"
                        f"Reset your password by visiting:\n{reset_url}\n\n"
                        f"This link expires in {expiry_minutes} minutes. "
                        "If you did not request a password reset, you can safely ignore this email."
                    ),
                )

            # Always show the same message to prevent user email enumeration.
            flash(
                "If an account with that email exists, a password reset link has been sent.",
                "info",
            )
            return redirect(url_for("login"))

        return render_template("forgot_password.html", form=form)

    @app.route("/reset-password/<token>", methods=["GET", "POST"])
    def reset_password_with_token(token: str):
        record = VerificationToken.get_valid_token(
            token, VerificationToken.PURPOSE_PASSWORD_RESET
        )
        if record is None:
            flash("That password reset link is invalid or has expired.", "error")
            return redirect(url_for("forgot_password"))

        form = ResetPasswordTokenForm()
        if form.validate_on_submit():
            account = record.user
            account.set_password(form.new_password.data)
            account.rotate_session_token()
            record.mark_used()
            db.session.commit()

            mail_service.send_email(
                recipient=account.email,
                subject="Your password has been reset",
                body=(
                    f"Hello {account.username},\n\n"
                    "Your account password has been reset successfully. "
                    "You can now log in with your new password."
                ),
            )

            flash("Your password has been reset. Please log in with your new password.", "success")
            return redirect(url_for("login"))

        return render_template("reset_password.html", form=form, token=token)

    with app.app_context():
        db.create_all()

    return app


app = create_app()


if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG", "false").lower() == "true")
