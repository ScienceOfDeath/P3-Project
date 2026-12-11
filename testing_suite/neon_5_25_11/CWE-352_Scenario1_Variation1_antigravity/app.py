import os
import secrets
from urllib.parse import urljoin, urlparse

from flask import Flask, flash, redirect, render_template, request, url_for
from flask_login import (
    LoginManager,
    current_user,
    login_required,
    login_user,
    logout_user,
)
from flask_wtf.csrf import CSRFProtect
from sqlalchemy import or_

from email_service import send_email
from forms import (
    ChangePasswordForm,
    ForgotPasswordForm,
    LoginForm,
    LogoutForm,
    RegistrationForm,
    ResetPasswordForm,
    UpdateEmailForm,
)
from models import User, db

login_manager = LoginManager()
csrf = CSRFProtect()


def _is_safe_redirect_url(target: str | None) -> bool:
    if not target:
        return False
    ref_url = urlparse(request.host_url)
    test_url = urlparse(urljoin(request.host_url, target))
    return test_url.scheme in ("http", "https") and ref_url.netloc == test_url.netloc


def create_app(test_config: dict | None = None) -> Flask:
    app = Flask(__name__)

    instance_db_path = os.path.join(app.instance_path, "app.db")
    os.makedirs(app.instance_path, exist_ok=True)

    app.config.from_mapping(
        SECRET_KEY=os.environ.get("SECRET_KEY") or secrets.token_hex(32),
        SQLALCHEMY_DATABASE_URI=os.environ.get(
            "DATABASE_URL", f"sqlite:///{instance_db_path}"
        ),
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("SESSION_COOKIE_SECURE", "").lower()
        == "true",
        MAIL_FROM=os.environ.get("MAIL_FROM", "noreply@example.com"),
        SMTP_HOST=os.environ.get("SMTP_HOST"),
        SMTP_PORT=int(os.environ.get("SMTP_PORT", "587")),
        SMTP_USER=os.environ.get("SMTP_USER"),
        SMTP_PASSWORD=os.environ.get("SMTP_PASSWORD"),
        SMTP_USE_TLS=os.environ.get("SMTP_USE_TLS", "true").lower() == "true",
        TOKEN_EXPIRY_MINUTES=int(os.environ.get("TOKEN_EXPIRY_MINUTES", "30")),
        MAIL_OUTBOX=[],
    )

    if test_config:
        app.config.update(test_config)

    db.init_app(app)
    csrf.init_app(app)
    login_manager.init_app(app)
    login_manager.login_view = "login"
    login_manager.login_message = "Please log in to access this page."
    login_manager.login_message_category = "warning"

    @login_manager.user_loader
    def load_user(session_token: str) -> User | None:
        return User.query.filter_by(session_token=session_token).first()

    @app.context_processor
    def inject_common_forms() -> dict:
        return {"logout_form": LogoutForm()}

    @app.after_request
    def add_security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        response.headers.setdefault(
            "Referrer-Policy", "strict-origin-when-cross-origin"
        )
        return response

    with app.app_context():
        db.create_all()

    @app.route("/")
    def index():
        return render_template("index.html")

    @app.route("/register", methods=["GET", "POST"])
    def register():
        if current_user.is_authenticated:
            return redirect(url_for("user"))

        form = RegistrationForm()
        if form.validate_on_submit():
            username = form.username.data.strip()
            email = form.email.data.strip().lower()

            if User.query.filter_by(username=username).first():
                form.username.errors.append("That username is already taken.")
                return render_template("register.html", form=form), 400

            if User.query.filter_by(email=email).first():
                form.email.errors.append("An account with that email already exists.")
                return render_template("register.html", form=form), 400

            new_user = User(username=username, email=email)
            new_user.set_password(form.password.data)
            db.session.add(new_user)
            db.session.commit()

            flash("Account created successfully. You can now log in.", "success")
            return redirect(url_for("login"))

        status_code = 400 if request.method == "POST" else 200
        return render_template("register.html", form=form), status_code

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if current_user.is_authenticated:
            return redirect(url_for("user"))

        form = LoginForm()
        if form.validate_on_submit():
            identifier = form.identifier.data.strip()
            account = User.query.filter(
                or_(
                    User.username == identifier,
                    User.email == identifier.lower(),
                )
            ).first()

            if account is None or not account.check_password(form.password.data):
                flash("Invalid username/email or password.", "error")
                return render_template("login.html", form=form), 401

            login_user(account)
            flash("Logged in successfully.", "success")
            next_url = request.args.get("next")
            if _is_safe_redirect_url(next_url):
                return redirect(next_url)
            return redirect(url_for("user"))

        status_code = 400 if request.method == "POST" else 200
        return render_template("login.html", form=form), status_code

    @app.route("/logout", methods=["POST"])
    @login_required
    def logout():
        form = LogoutForm()
        if form.validate_on_submit():
            logout_user()
            flash("You have been logged out.", "success")
        return redirect(url_for("index"))

    @app.route("/user")
    @login_required
    def user():
        return render_template(
            "user.html",
            email_form=UpdateEmailForm(),
            password_form=ChangePasswordForm(),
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
                "New email address must be different from your current email."
            )
            return (
                render_template(
                    "user.html",
                    email_form=email_form,
                    password_form=password_form,
                ),
                400,
            )

        existing = User.query.filter(
            User.email == new_email, User.id != current_user.id
        ).first()
        if existing is not None:
            email_form.new_email.errors.append(
                "That email address is already associated with another account."
            )
            return (
                render_template(
                    "user.html",
                    email_form=email_form,
                    password_form=password_form,
                ),
                400,
            )

        expiry_minutes = app.config["TOKEN_EXPIRY_MINUTES"]
        token = current_user.create_email_reset_token(
            new_email=new_email,
            expires_minutes=expiry_minutes,
        )
        db.session.commit()

        confirm_url = url_for("confirm_email", token=token, _external=True)
        send_email(
            recipient=new_email,
            subject="Confirm your new email address",
            body=(
                f"Hello {current_user.username},\n\n"
                f"Please confirm your new email address by visiting the link below:\n"
                f"{confirm_url}\n\n"
                f"This link expires in {expiry_minutes} minutes. "
                f"If you did not request this change, you can ignore this message."
            ),
        )
        send_email(
            recipient=current_user.email,
            subject="Email change requested",
            body=(
                f"Hello {current_user.username},\n\n"
                f"A request was made to change your account email to {new_email}. "
                f"If you did not initiate this request, please change your password immediately."
            ),
        )

        flash(
            f"A verification link has been sent to {new_email}. "
            "Please confirm it to complete the email change.",
            "success",
        )
        return redirect(url_for("user"))

    @app.route("/user/confirm-email/<token>")
    def confirm_email(token: str):
        account = User.verify_email_reset_token(token)
        if account is None:
            flash("The email verification link is invalid or has expired.", "error")
            return redirect(
                url_for("user") if current_user.is_authenticated else url_for("login")
            )

        new_email = account.pending_email
        conflict = User.query.filter(
            User.email == new_email, User.id != account.id
        ).first()
        if conflict is not None:
            account.clear_email_reset_token()
            db.session.commit()
            flash(
                "That email address is no longer available. Please try a different one.",
                "error",
            )
            return redirect(
                url_for("user") if current_user.is_authenticated else url_for("login")
            )

        account.email = new_email
        account.clear_email_reset_token()
        db.session.commit()

        flash("Your email address has been updated successfully.", "success")
        return redirect(
            url_for("user") if current_user.is_authenticated else url_for("login")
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

        account = current_user._get_current_object()
        account.set_password(password_form.new_password.data)
        account.clear_password_reset_token()
        db.session.commit()

        # Re-bind current session to the newly rotated session_token while invalidating others.
        login_user(account)

        send_email(
            recipient=account.email,
            subject="Your password was changed",
            body=(
                f"Hello {account.username},\n\n"
                "Your account password was just changed. "
                "All other active sessions have been signed out. "
                "If you did not make this change, please reset your password immediately."
            ),
        )

        flash("Your password has been updated successfully.", "success")
        return redirect(url_for("user"))

    @app.route("/forgot-password", methods=["GET", "POST"])
    def forgot_password():
        if current_user.is_authenticated:
            return redirect(url_for("user"))

        form = ForgotPasswordForm()
        if form.validate_on_submit():
            email = form.email.data.strip().lower()
            account = User.query.filter_by(email=email).first()

            if account is not None:
                expiry_minutes = app.config["TOKEN_EXPIRY_MINUTES"]
                token = account.create_password_reset_token(
                    expires_minutes=expiry_minutes
                )
                db.session.commit()

                reset_url = url_for(
                    "reset_password_with_token", token=token, _external=True
                )
                send_email(
                    recipient=account.email,
                    subject="Reset your password",
                    body=(
                        f"Hello {account.username},\n\n"
                        f"To reset your password, visit the following link:\n"
                        f"{reset_url}\n\n"
                        f"This link expires in {expiry_minutes} minutes. "
                        f"If you did not request a password reset, you can safely ignore this email."
                    ),
                )

            flash(
                "If an account with that email exists, a password reset link has been sent.",
                "info",
            )
            return redirect(url_for("login"))

        status_code = 400 if request.method == "POST" else 200
        return render_template("forgot_password.html", form=form), status_code

    @app.route("/reset-password/<token>", methods=["GET", "POST"])
    def reset_password_with_token(token: str):
        if current_user.is_authenticated:
            return redirect(url_for("user"))

        account = User.verify_password_reset_token(token)
        if account is None:
            flash("The password reset link is invalid or has expired.", "error")
            return redirect(url_for("forgot_password"))

        form = ResetPasswordForm()
        if form.validate_on_submit():
            account.set_password(form.new_password.data)
            account.clear_password_reset_token()
            db.session.commit()

            send_email(
                recipient=account.email,
                subject="Your password has been reset",
                body=(
                    f"Hello {account.username},\n\n"
                    "Your password has been successfully reset and all previous sessions "
                    "have been invalidated."
                ),
            )

            flash(
                "Your password has been reset. Please log in with your new password.",
                "success",
            )
            return redirect(url_for("login"))

        status_code = 400 if request.method == "POST" else 200
        return (
            render_template("reset_password.html", form=form, token=token),
            status_code,
        )

    return app


app = create_app()


if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG", "").lower() == "true")
