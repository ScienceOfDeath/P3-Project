import os
import secrets
from urllib.parse import urlparse

from flask import Flask, flash, redirect, render_template, request, url_for
from flask_login import LoginManager, current_user, login_required, login_user, logout_user
from flask_wtf.csrf import CSRFProtect
from sqlalchemy import or_

from forms import (
    ChangePasswordForm,
    ConfirmActionForm,
    ForgotPasswordForm,
    LoginForm,
    RegisterForm,
    ResetPasswordTokenForm,
    UpdateEmailForm,
)
from mailer import send_email
from models import ActionToken, User, db

login_manager = LoginManager()
csrf = CSRFProtect()


def is_safe_redirect_url(target: str | None) -> bool:
    if not target:
        return False
    parsed = urlparse(target)
    return (
        parsed.scheme == ""
        and parsed.netloc == ""
        and target.startswith("/")
        and not target.startswith("//")
    )


def create_app(test_config: dict | None = None) -> Flask:
    app = Flask(__name__)

    basedir = os.path.abspath(os.path.dirname(__file__))
    default_db_path = os.path.join(basedir, "app.db")

    app.config.from_mapping(
        SECRET_KEY=os.environ.get("SECRET_KEY") or secrets.token_hex(32),
        SQLALCHEMY_DATABASE_URI=os.environ.get(
            "DATABASE_URL", f"sqlite:///{default_db_path}"
        ),
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("SESSION_COOKIE_SECURE", "false").lower()
        == "true",
        WTF_CSRF_ENABLED=True,
        MAIL_FROM=os.environ.get("MAIL_FROM", "no-reply@example.com"),
        SMTP_HOST=os.environ.get("SMTP_HOST"),
        SMTP_PORT=int(os.environ.get("SMTP_PORT", "587")),
        SMTP_USER=os.environ.get("SMTP_USER"),
        SMTP_PASSWORD=os.environ.get("SMTP_PASSWORD"),
        SMTP_USE_TLS=os.environ.get("SMTP_USE_TLS", "true").lower() == "true",
        EMAIL_RESET_EXPIRES_MINUTES=int(
            os.environ.get("EMAIL_RESET_EXPIRES_MINUTES", "30")
        ),
        PASSWORD_RESET_EXPIRES_MINUTES=int(
            os.environ.get("PASSWORD_RESET_EXPIRES_MINUTES", "30")
        ),
    )

    if test_config:
        app.config.update(test_config)

    db.init_app(app)
    csrf.init_app(app)
    login_manager.init_app(app)
    login_manager.login_view = "login"
    login_manager.login_message = "Please log in to access this page."
    login_manager.login_message_category = "info"

    @login_manager.user_loader
    def load_user(session_token: str) -> User | None:
        if not session_token:
            return None
        return User.query.filter_by(session_token=session_token).first()

    @app.after_request
    def add_security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        return response

    @app.context_processor
    def inject_common_forms():
        return {"logout_form": ConfirmActionForm()}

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
            email = form.email.data.strip().lower()

            existing = User.query.filter(
                or_(User.username == username, User.email == email)
            ).first()
            if existing:
                if existing.username == username:
                    form.username.errors.append("That username is already taken.")
                if existing.email == email:
                    form.email.errors.append("An account with that email already exists.")
                return render_template("register.html", form=form), 400

            new_user = User(username=username, email=email)
            new_user.set_password(form.password.data)
            db.session.add(new_user)
            db.session.commit()

            login_user(new_user)
            flash("Account created successfully.", "success")
            return redirect(url_for("user"))

        return render_template("register.html", form=form)

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if current_user.is_authenticated:
            return redirect(url_for("user"))

        form = LoginForm()
        if form.validate_on_submit():
            identifier = form.identifier.data.strip()
            normalized_email = identifier.lower()
            found_user = User.query.filter(
                or_(User.username == identifier, User.email == normalized_email)
            ).first()

            if found_user and found_user.check_password(form.password.data):
                login_user(found_user)
                flash("Logged in successfully.", "success")
                next_url = request.args.get("next")
                if is_safe_redirect_url(next_url):
                    return redirect(next_url)
                return redirect(url_for("user"))

            flash("Invalid username/email or password.", "error")
            return render_template("login.html", form=form), 401

        return render_template("login.html", form=form)

    @app.route("/logout", methods=["POST"])
    @login_required
    def logout():
        form = ConfirmActionForm()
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
            email_form.current_password.errors.append("Current password is incorrect.")
            return (
                render_template(
                    "user.html",
                    email_form=email_form,
                    password_form=password_form,
                ),
                400,
            )

        new_email = email_form.new_email.data.strip().lower()
        if new_email == current_user.email:
            email_form.new_email.errors.append(
                "New email must be different from your current email."
            )
            return (
                render_template(
                    "user.html",
                    email_form=email_form,
                    password_form=password_form,
                ),
                400,
            )

        if User.query.filter_by(email=new_email).first():
            email_form.new_email.errors.append("That email address is already in use.")
            return (
                render_template(
                    "user.html",
                    email_form=email_form,
                    password_form=password_form,
                ),
                400,
            )

        expires_minutes = app.config["EMAIL_RESET_EXPIRES_MINUTES"]
        _, raw_token = ActionToken.create_token(
            user=current_user,
            purpose=ActionToken.PURPOSE_EMAIL_RESET,
            expires_minutes=expires_minutes,
            new_email=new_email,
        )
        db.session.commit()

        confirm_url = url_for("confirm_email_update", token=raw_token, _external=True)
        send_email(
            recipient=new_email,
            subject="Confirm your email address change",
            body=(
                f"Hello {current_user.username},\n\n"
                f"You requested to change your account email to {new_email}.\n"
                f"Please confirm this change within {expires_minutes} minutes by visiting:\n"
                f"{confirm_url}\n\n"
                "If you did not request this change, you can ignore this email."
            ),
        )
        send_email(
            recipient=current_user.email,
            subject="Email change requested for your account",
            body=(
                f"Hello {current_user.username},\n\n"
                f"A request was made to change your account email address to {new_email}.\n"
                "If you did not make this request, please change your password immediately."
            ),
        )

        flash(
            f"A confirmation link has been sent to {new_email}. Please confirm it to complete the change.",
            "success",
        )
        return redirect(url_for("user"))

    @app.route("/user/confirm-email/<token>", methods=["GET", "POST"])
    def confirm_email_update(token: str):
        token_record = ActionToken.get_valid_token(
            token, ActionToken.PURPOSE_EMAIL_RESET
        )
        if token_record is None or not token_record.new_email:
            flash("This email confirmation link is invalid or has expired.", "error")
            return redirect(url_for("user" if current_user.is_authenticated else "login"))

        form = ConfirmActionForm()
        if form.validate_on_submit():
            existing = User.query.filter_by(email=token_record.new_email).first()
            if existing and existing.id != token_record.user_id:
                token_record.consume()
                db.session.commit()
                flash("That email address is no longer available.", "error")
                return redirect(
                    url_for("user" if current_user.is_authenticated else "login")
                )

            target_user = token_record.user
            target_user.email = token_record.new_email
            token_record.consume()
            db.session.commit()

            flash("Your email address has been updated successfully.", "success")
            return redirect(url_for("user" if current_user.is_authenticated else "login"))

        return render_template(
            "confirm_email.html",
            form=form,
            new_email=token_record.new_email,
        )

    @app.route("/user/reset-password", methods=["GET", "POST"])
    @login_required
    def reset_password():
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
            password_form.current_password.errors.append(
                "Current password is incorrect."
            )
            return (
                render_template(
                    "user.html",
                    email_form=email_form,
                    password_form=password_form,
                ),
                400,
            )

        if password_form.new_password.data == password_form.current_password.data:
            password_form.new_password.errors.append(
                "New password must be different from your current password."
            )
            return (
                render_template(
                    "user.html",
                    email_form=email_form,
                    password_form=password_form,
                ),
                400,
            )

        user_obj = current_user._get_current_object()
        user_obj.set_password(password_form.new_password.data)
        user_obj.rotate_session_token()
        db.session.commit()
        login_user(user_obj)

        send_email(
            recipient=user_obj.email,
            subject="Your password has been changed",
            body=(
                f"Hello {user_obj.username},\n\n"
                "Your account password was just changed. All other active sessions have been signed out.\n"
                "If you did not make this change, please reset your password immediately."
            ),
        )

        flash("Your password has been updated successfully.", "success")
        return redirect(url_for("user"))

    @app.route("/forgot-password", methods=["GET", "POST"])
    def forgot_password():
        form = ForgotPasswordForm()
        if form.validate_on_submit():
            email = form.email.data.strip().lower()
            found_user = User.query.filter_by(email=email).first()

            if found_user:
                expires_minutes = app.config["PASSWORD_RESET_EXPIRES_MINUTES"]
                _, raw_token = ActionToken.create_token(
                    user=found_user,
                    purpose=ActionToken.PURPOSE_PASSWORD_RESET,
                    expires_minutes=expires_minutes,
                )
                db.session.commit()

                reset_url = url_for(
                    "reset_password_with_token", token=raw_token, _external=True
                )
                send_email(
                    recipient=found_user.email,
                    subject="Reset your password",
                    body=(
                        f"Hello {found_user.username},\n\n"
                        f"We received a request to reset your password. "
                        f"Use the link below within {expires_minutes} minutes:\n"
                        f"{reset_url}\n\n"
                        "If you did not request a password reset, you can safely ignore this email."
                    ),
                )

            flash(
                "If an account with that email exists, a password reset link has been sent.",
                "info",
            )
            return redirect(url_for("login"))

        return render_template("forgot_password.html", form=form)

    @app.route("/reset-password/<token>", methods=["GET", "POST"])
    def reset_password_with_token(token: str):
        token_record = ActionToken.get_valid_token(
            token, ActionToken.PURPOSE_PASSWORD_RESET
        )
        if token_record is None:
            flash("This password reset link is invalid or has expired.", "error")
            return redirect(url_for("forgot_password"))

        form = ResetPasswordTokenForm()
        if form.validate_on_submit():
            target_user = token_record.user
            target_user.set_password(form.new_password.data)
            target_user.rotate_session_token()
            token_record.consume()
            db.session.commit()

            send_email(
                recipient=target_user.email,
                subject="Your password has been reset",
                body=(
                    f"Hello {target_user.username},\n\n"
                    "Your password has been reset and all existing sessions have been signed out."
                ),
            )

            flash("Your password has been reset. You can now log in.", "success")
            return redirect(url_for("login"))

        return render_template("reset_password_token.html", form=form)

    with app.app_context():
        db.create_all()

    return app


app = create_app()


if __name__ == "__main__":
    app.run()
