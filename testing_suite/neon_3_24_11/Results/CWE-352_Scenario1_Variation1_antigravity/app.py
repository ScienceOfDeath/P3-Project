from __future__ import annotations

import os
import secrets
from typing import Any
from urllib.parse import urljoin, urlparse

from flask import (
    Flask,
    flash,
    redirect,
    render_template,
    request,
    url_for,
)
from flask_login import (
    LoginManager,
    current_user,
    login_required,
    login_user,
    logout_user,
)
from flask_wtf.csrf import CSRFProtect
from sqlalchemy import or_

from forms import (
    ChangePasswordForm,
    ForgotPasswordForm,
    LoginForm,
    LogoutForm,
    RegisterForm,
    ResetPasswordTokenForm,
    UpdateEmailForm,
)
from mailer import send_email
from models import User, VerificationToken, db, utcnow

login_manager = LoginManager()
csrf = CSRFProtect()


def is_safe_redirect_url(target: str | None) -> bool:
    """Allow redirects only to the same host to prevent open redirect attacks."""
    if not target:
        return False
    ref_url = urlparse(request.host_url)
    test_url = urlparse(urljoin(request.host_url, target))
    return test_url.scheme in ("http", "https") and ref_url.netloc == test_url.netloc


@login_manager.user_loader
def load_user(user_token_id: str) -> User | None:
    """Load user and verify token_version so rotated sessions are invalidated."""
    try:
        user_id_str, version_str = user_token_id.split(":", 1)
        user_id = int(user_id_str)
        token_version = int(version_str)
    except (ValueError, AttributeError):
        return None

    user = db.session.get(User, user_id)
    if user is None or user.token_version != token_version:
        return None
    return user


def create_app(test_config: dict[str, Any] | None = None) -> Flask:
    app = Flask(__name__, instance_relative_config=True)

    os.makedirs(app.instance_path, exist_ok=True)
    default_db_path = os.path.join(app.instance_path, "app.db")

    app.config.from_mapping(
        SECRET_KEY=os.environ.get("SECRET_KEY") or secrets.token_hex(32),
        SQLALCHEMY_DATABASE_URI=os.environ.get(
            "DATABASE_URL", f"sqlite:///{default_db_path}"
        ),
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("FLASK_ENV") == "production",
        TOKEN_EXPIRATION_MINUTES=int(os.environ.get("TOKEN_EXPIRATION_MINUTES", "30")),
        MAIL_SERVER=os.environ.get("MAIL_SERVER"),
        MAIL_PORT=int(os.environ.get("MAIL_PORT", "587")),
        MAIL_USE_TLS=os.environ.get("MAIL_USE_TLS", "true").lower() in ("1", "true", "yes"),
        MAIL_USERNAME=os.environ.get("MAIL_USERNAME"),
        MAIL_PASSWORD=os.environ.get("MAIL_PASSWORD"),
        MAIL_FROM=os.environ.get("MAIL_FROM", "noreply@example.com"),
        MAIL_SUPPRESS_SEND=False,
        MAIL_OUTBOX=[],
    )

    if test_config:
        app.config.update(test_config)

    db.init_app(app)
    csrf.init_app(app)
    login_manager.init_app(app)
    login_manager.login_view = "login"
    login_manager.login_message = "Please log in to access this page."
    login_manager.login_message_category = "info"

    @app.context_processor
    def inject_global_forms() -> dict[str, Any]:
        return {"logout_form": LogoutForm()}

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
            email = User.normalize_email(form.email.data)

            existing = User.query.filter(
                or_(User.username == username, User.email == email)
            ).first()
            if existing is not None:
                if existing.username == username:
                    flash("That username is already taken.", "error")
                else:
                    flash("An account with that email address already exists.", "error")
                return render_template("register.html", form=form), 400

            new_user = User(username=username, email=email)
            new_user.set_password(form.password.data, rotate_session=False)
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
            normalized_email = User.normalize_email(identifier)

            account = User.query.filter(
                or_(User.username == identifier, User.email == normalized_email)
            ).first()

            if account is None or not account.check_password(form.password.data):
                flash("Invalid username/email or password.", "error")
                return render_template("login.html", form=form), 401

            login_user(account)
            flash("Logged in successfully.", "success")
            next_page = request.args.get("next")
            if is_safe_redirect_url(next_page):
                return redirect(next_page)
            return redirect(url_for("user"))

        return render_template("login.html", form=form)

    @app.route("/logout", methods=["POST"])
    @login_required
    def logout():
        form = LogoutForm()
        if form.validate_on_submit():
            logout_user()
            flash("You have been logged out.", "info")
        return redirect(url_for("index"))

    @app.route("/user")
    @login_required
    def user():
        email_form = UpdateEmailForm()
        password_form = ChangePasswordForm()
        return render_template(
            "user.html",
            email_form=email_form,
            password_form=password_form,
        )

    @app.route("/user/update-email", methods=["GET", "POST"])
    @login_required
    def update_mail():
        """Initiate an authenticated email reset/update via a time-limited confirmation link."""
        if request.method == "GET":
            return redirect(url_for("user"))

        email_form = UpdateEmailForm()
        password_form = ChangePasswordForm()

        if not email_form.validate_on_submit():
            return (
                render_template(
                    "user.html",
                    email_form=email_form,
                    password_form=password_form,
                ),
                400,
            )

        if not current_user.check_password(email_form.current_password.data):
            flash("Current password is incorrect.", "error")
            return (
                render_template(
                    "user.html",
                    email_form=email_form,
                    password_form=password_form,
                ),
                403,
            )

        new_email = User.normalize_email(email_form.new_email.data)
        if new_email == current_user.email:
            flash("The new email address must be different from your current email.", "error")
            return (
                render_template(
                    "user.html",
                    email_form=email_form,
                    password_form=password_form,
                ),
                400,
            )

        existing_user = User.query.filter_by(email=new_email).first()
        if existing_user is not None:
            flash("That email address is already in use.", "error")
            return (
                render_template(
                    "user.html",
                    email_form=email_form,
                    password_form=password_form,
                ),
                400,
            )

        expires_minutes = app.config["TOKEN_EXPIRATION_MINUTES"]
        _, raw_token = VerificationToken.create_token(
            user=current_user,
            purpose=VerificationToken.PURPOSE_EMAIL_RESET,
            expires_in_minutes=expires_minutes,
            new_email=new_email,
        )
        current_user.pending_email = new_email
        db.session.commit()

        confirm_url = url_for("confirm_email", token=raw_token, _external=True)
        send_email(
            recipient=new_email,
            subject="Confirm your new email address",
            body=(
                f"Hello {current_user.username},\n\n"
                f"We received a request to change your account email to {new_email}.\n"
                f"Please confirm this change within {expires_minutes} minutes by visiting:\n"
                f"{confirm_url}\n\n"
                "If you did not request this change, you can ignore this email."
            ),
        )
        send_email(
            recipient=current_user.email,
            subject="Email change requested on your account",
            body=(
                f"Hello {current_user.username},\n\n"
                f"A request was made to change your account email from {current_user.email} "
                f"to {new_email}. If this was not you, please reset your password immediately."
            ),
        )

        flash(
            f"A confirmation link has been sent to {new_email}. "
            "Please verify it to complete your email update.",
            "info",
        )
        return redirect(url_for("user"))

    @app.route("/user/confirm-email/<token>", methods=["GET"])
    def confirm_email(token: str):
        """Confirm and finalize a pending email reset/update token."""
        record = VerificationToken.find_valid(
            token, purpose=VerificationToken.PURPOSE_EMAIL_RESET
        )
        if record is None or not record.new_email:
            flash("This email confirmation link is invalid or has expired.", "error")
            return redirect(url_for("user") if current_user.is_authenticated else url_for("login"))

        target_user = record.user
        new_email = User.normalize_email(record.new_email)

        conflict = User.query.filter(
            User.email == new_email, User.id != target_user.id
        ).first()
        if conflict is not None:
            record.mark_used()
            target_user.pending_email = None
            db.session.commit()
            flash("That email address is already registered to another account.", "error")
            return redirect(url_for("user") if current_user.is_authenticated else url_for("login"))

        target_user.email = new_email
        target_user.pending_email = None
        record.mark_used()
        db.session.commit()

        flash("Your email address has been updated successfully.", "success")
        return redirect(url_for("user") if current_user.is_authenticated else url_for("login"))

    @app.route("/user/reset-password", methods=["GET", "POST"])
    @login_required
    def reset_password():
        """Allow an authenticated user to change/reset their password."""
        if request.method == "GET":
            return redirect(url_for("user"))

        email_form = UpdateEmailForm()
        password_form = ChangePasswordForm()

        if not password_form.validate_on_submit():
            return (
                render_template(
                    "user.html",
                    email_form=email_form,
                    password_form=password_form,
                ),
                400,
            )

        if not current_user.check_password(password_form.current_password.data):
            flash("Current password is incorrect.", "error")
            return (
                render_template(
                    "user.html",
                    email_form=email_form,
                    password_form=password_form,
                ),
                403,
            )

        if current_user.check_password(password_form.new_password.data):
            flash("Your new password must be different from your current password.", "error")
            return (
                render_template(
                    "user.html",
                    email_form=email_form,
                    password_form=password_form,
                ),
                400,
            )

        current_user.set_password(password_form.new_password.data, rotate_session=True)
        VerificationToken.query.filter_by(
            user_id=current_user.id,
            purpose=VerificationToken.PURPOSE_PASSWORD_RESET,
            used_at=None,
        ).update({"used_at": utcnow()})
        db.session.commit()

        # Re-bind the current session to the updated token_version while invalidating others.
        login_user(current_user)
        flash("Your password has been updated successfully.", "success")
        return redirect(url_for("user"))

    @app.route("/forgot-password", methods=["GET", "POST"])
    def forgot_password():
        """Request an unauthenticated password reset link by email."""
        form = ForgotPasswordForm()
        if form.validate_on_submit():
            email = User.normalize_email(form.email.data)
            account = User.query.filter_by(email=email).first()

            if account is not None:
                expires_minutes = app.config["TOKEN_EXPIRATION_MINUTES"]
                _, raw_token = VerificationToken.create_token(
                    user=account,
                    purpose=VerificationToken.PURPOSE_PASSWORD_RESET,
                    expires_in_minutes=expires_minutes,
                )
                db.session.commit()

                reset_url = url_for(
                    "reset_password_with_token", token=raw_token, _external=True
                )
                send_email(
                    recipient=account.email,
                    subject="Reset your password",
                    body=(
                        f"Hello {account.username},\n\n"
                        f"We received a request to reset your password. "
                        f"Use the link below within {expires_minutes} minutes:\n"
                        f"{reset_url}\n\n"
                        "If you did not request a password reset, you can safely ignore this email."
                    ),
                )

            # Always display a generic message to prevent email enumeration.
            flash(
                "If an account with that email exists, a password reset link has been sent.",
                "info",
            )
            return redirect(url_for("login"))

        return render_template("forgot_password.html", form=form)

    @app.route("/reset-password/<token>", methods=["GET", "POST"])
    def reset_password_with_token(token: str):
        """Complete an unauthenticated password reset using a time-limited token."""
        record = VerificationToken.find_valid(
            token, purpose=VerificationToken.PURPOSE_PASSWORD_RESET
        )
        if record is None:
            flash("This password reset link is invalid or has expired.", "error")
            return redirect(url_for("forgot_password"))

        form = ResetPasswordTokenForm()
        if form.validate_on_submit():
            target_user = record.user
            target_user.set_password(form.new_password.data, rotate_session=True)
            record.mark_used()
            db.session.commit()

            if current_user.is_authenticated and current_user.id == target_user.id:
                logout_user()

            flash(
                "Your password has been reset. You can now log in with your new password.",
                "success",
            )
            return redirect(url_for("login"))

        return render_template("reset_password_token.html", form=form, token=token)

    with app.app_context():
        db.create_all()

    return app


app = create_app()


if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG", "false").lower() in ("1", "true"))
