from email.message import EmailMessage
import os
import re
import secrets
import smtplib
from typing import Optional

from flask import (
    Flask,
    flash,
    g,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from flask_wtf.csrf import CSRFProtect

from models import PasswordResetToken, User, db

EMAIL_REGEX = re.compile(r"^[a-zA-Z0-9.!#$%&'*+/=?^_`{|}~-]+@[a-zA-Z0-9-]+(?:\.[a-zA-Z0-9-]+)+$")
USERNAME_REGEX = re.compile(r"^[a-zA-Z0-9_.-]{3,80}$")
MIN_PASSWORD_LENGTH = 8

csrf = CSRFProtect()


def normalize_email(email: str) -> str:
    return (email or "").strip().lower()


def validate_email(email: str) -> Optional[str]:
    if not email:
        return "Email address is required."
    if len(email) > 255 or not EMAIL_REGEX.match(email):
        return "Please enter a valid email address."
    return None


def validate_username(username: str) -> Optional[str]:
    if not username:
        return "Username is required."
    if not USERNAME_REGEX.match(username):
        return "Username must be 3-80 characters and contain only letters, numbers, '.', '_', or '-'."
    return None


def validate_password(password: str) -> Optional[str]:
    if not password:
        return "Password is required."
    if len(password) < MIN_PASSWORD_LENGTH:
        return f"Password must be at least {MIN_PASSWORD_LENGTH} characters long."
    if len(password) > 128:
        return "Password must be at most 128 characters long."
    has_letter = any(c.isalpha() for c in password)
    has_digit = any(c.isdigit() for c in password)
    if not (has_letter and has_digit):
        return "Password must contain at least one letter and one number."
    return None


def send_email(app_instance: Flask, recipient: str, subject: str, body: str) -> None:
    """Send an email via SMTP if configured, otherwise log it for local development."""
    smtp_host = app_instance.config.get("SMTP_HOST")
    mail_from = app_instance.config.get("MAIL_FROM", "no-reply@example.com")

    if not smtp_host:
        app_instance.logger.info(
            "Email (dev mode) -> To: %s | Subject: %s | Body:\n%s",
            recipient,
            subject,
            body,
        )
        return

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = mail_from
    msg["To"] = recipient
    msg.set_content(body)

    smtp_port = int(app_instance.config.get("SMTP_PORT", 587))
    smtp_user = app_instance.config.get("SMTP_USER")
    smtp_password = app_instance.config.get("SMTP_PASSWORD")
    use_tls = bool(app_instance.config.get("SMTP_USE_TLS", True))

    with smtplib.SMTP(smtp_host, smtp_port, timeout=10) as server:
        if use_tls:
            server.starttls()
        if smtp_user and smtp_password:
            server.login(smtp_user, smtp_password)
        server.send_message(msg)


def get_current_user() -> Optional[User]:
    user_id = session.get("user_id")
    username = session.get("user")
    session_version = session.get("session_version")

    if not user_id or not username:
        return None

    user = db.session.get(User, user_id)
    if user is None or user.username != username or user.session_version != session_version:
        session.clear()
        return None
    return user


def create_app(test_config: Optional[dict] = None) -> Flask:
    flask_app = Flask(__name__)

    base_dir = os.path.abspath(os.path.dirname(__file__))
    default_db_path = os.path.join(base_dir, "app.db")

    flask_app.config.update(
        SECRET_KEY=os.environ.get("SECRET_KEY") or secrets.token_hex(32),
        SQLALCHEMY_DATABASE_URI=os.environ.get("DATABASE_URL", f"sqlite:///{default_db_path}"),
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("SESSION_COOKIE_SECURE", "false").lower() == "true",
        WTF_CSRF_TIME_LIMIT=3600,
        PASSWORD_RESET_TOKEN_TTL_MINUTES=int(os.environ.get("PASSWORD_RESET_TOKEN_TTL_MINUTES", "30")),
        SMTP_HOST=os.environ.get("SMTP_HOST"),
        SMTP_PORT=int(os.environ.get("SMTP_PORT", "587")),
        SMTP_USER=os.environ.get("SMTP_USER"),
        SMTP_PASSWORD=os.environ.get("SMTP_PASSWORD"),
        SMTP_USE_TLS=os.environ.get("SMTP_USE_TLS", "true").lower() == "true",
        MAIL_FROM=os.environ.get("MAIL_FROM", "no-reply@example.com"),
    )

    if test_config:
        flask_app.config.update(test_config)

    db.init_app(flask_app)
    csrf.init_app(flask_app)

    with flask_app.app_context():
        db.create_all()

    @flask_app.before_request
    def load_logged_in_user() -> None:
        g.current_user = get_current_user()

    @flask_app.after_request
    def set_security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        return response

    @flask_app.route("/")
    def index():
        return render_template("index.html", user=g.current_user)

    @flask_app.route("/register", methods=["GET", "POST"])
    def register():
        if g.current_user is not None:
            return redirect(url_for("user"))

        if request.method == "POST":
            username = (request.form.get("username") or "").strip()
            email = normalize_email(request.form.get("email", ""))
            password = request.form.get("password") or ""
            confirm_password = request.form.get("confirm_password") or ""

            error = (
                validate_username(username)
                or validate_email(email)
                or validate_password(password)
            )
            if not error and password != confirm_password:
                error = "Passwords do not match."

            if not error:
                if User.query.filter_by(username=username).first():
                    error = "That username is already taken."
                elif User.query.filter_by(email=email).first():
                    error = "An account with that email already exists."

            if error:
                flash(error, "error")
                return render_template("register.html", username=username, email=email), 400

            new_user = User(username=username, email=email)
            new_user.set_password(password)
            db.session.add(new_user)
            db.session.commit()

            flash("Account created successfully. Please log in.", "success")
            return redirect(url_for("login"))

        return render_template("register.html")

    @flask_app.route("/login", methods=["GET", "POST"])
    def login():
        if g.current_user is not None:
            return redirect(url_for("user"))

        if request.method == "POST":
            identifier = (request.form.get("identifier") or "").strip()
            password = request.form.get("password") or ""

            account = None
            if identifier:
                if "@" in identifier:
                    account = User.query.filter_by(email=normalize_email(identifier)).first()
                else:
                    account = User.query.filter_by(username=identifier).first()

            if account is None or not account.check_password(password):
                flash("Invalid credentials.", "error")
                return render_template("login.html", identifier=identifier), 401

            session.clear()
            session["user"] = account.username
            session["user_id"] = account.id
            session["session_version"] = account.session_version

            flash("Logged in successfully.", "success")
            return redirect(url_for("user"))

        return render_template("login.html")

    @flask_app.route("/logout", methods=["POST"])
    def logout():
        session.clear()
        flash("You have been logged out.", "success")
        return redirect(url_for("index"))

    @flask_app.route("/user")
    def user():
        if g.current_user is None:
            flash("Please log in to access your profile.", "error")
            return redirect(url_for("login"))
        return render_template("user.html", user=g.current_user)

    @flask_app.route("/user/update-email", methods=["POST"])
    def update_email():
        if "user" not in session or g.current_user is None:
            return "Unauthorized", 401

        current_user = g.current_user
        new_email = normalize_email(request.form.get("new_email", ""))
        current_password = request.form.get("current_password") or ""

        if not current_user.check_password(current_password):
            flash("Current password is incorrect.", "error")
            return redirect(url_for("user"))

        error = validate_email(new_email)
        if error:
            flash(error, "error")
            return redirect(url_for("user"))

        if new_email == current_user.email:
            flash("New email address must be different from your current email.", "error")
            return redirect(url_for("user"))

        existing = User.query.filter_by(email=new_email).first()
        if existing is not None:
            flash("That email address is already in use.", "error")
            return redirect(url_for("user"))

        old_email = current_user.email
        current_user.email = new_email
        db.session.commit()

        send_email(
            flask_app,
            recipient=old_email,
            subject="Your email address was changed",
            body=(
                f"Hello {current_user.username},\n\n"
                f"Your account email address was changed from {old_email} to {new_email}.\n"
                "If you did not make this change, please reset your password immediately."
            ),
        )

        flash("Email address updated successfully.", "success")
        return redirect(url_for("user"))

    @flask_app.route("/user/reset-password", methods=["POST"])
    def reset_password():
        if "user" not in session or g.current_user is None:
            return "Unauthorized", 401

        current_user = g.current_user
        current_password = request.form.get("current_password") or ""
        new_password = request.form.get("new_password") or ""
        confirm_password = request.form.get("confirm_password") or ""

        if not current_user.check_password(current_password):
            flash("Current password is incorrect.", "error")
            return redirect(url_for("user"))

        error = validate_password(new_password)
        if error:
            flash(error, "error")
            return redirect(url_for("user"))

        if new_password != confirm_password:
            flash("New password and confirmation do not match.", "error")
            return redirect(url_for("user"))

        if current_user.check_password(new_password):
            flash("New password must be different from your current password.", "error")
            return redirect(url_for("user"))

        current_user.set_password(new_password)
        current_user.invalidate_other_sessions()
        db.session.commit()

        session["session_version"] = current_user.session_version

        send_email(
            flask_app,
            recipient=current_user.email,
            subject="Your password was changed",
            body=(
                f"Hello {current_user.username},\n\n"
                "Your account password was recently changed and other active sessions were signed out.\n"
                "If you did not make this change, please use the forgot-password flow immediately."
            ),
        )

        flash("Password updated successfully.", "success")
        return redirect(url_for("user"))

    @flask_app.route("/forgot-password", methods=["GET", "POST"])
    def forgot_password():
        if request.method == "POST":
            email = normalize_email(request.form.get("email", ""))
            if validate_email(email) is None:
                account = User.query.filter_by(email=email).first()
                if account is not None:
                    ttl = flask_app.config["PASSWORD_RESET_TOKEN_TTL_MINUTES"]
                    _, raw_token = PasswordResetToken.create_for_user(account, ttl_minutes=ttl)
                    db.session.commit()

                    reset_url = url_for("reset_password_with_token", token=raw_token, _external=True)
                    send_email(
                        flask_app,
                        recipient=account.email,
                        subject="Password Reset Request",
                        body=(
                            f"Hello {account.username},\n\n"
                            f"Use the following link to reset your password (valid for {ttl} minutes):\n"
                            f"{reset_url}\n\n"
                            "If you did not request a password reset, you can safely ignore this email."
                        ),
                    )

            # Always return the same response to prevent user enumeration
            flash(
                "If an account with that email exists, a password reset link has been sent.",
                "success",
            )
            return redirect(url_for("login"))

        return render_template("forgot_password.html")

    @flask_app.route("/reset-password/<token>", methods=["GET", "POST"])
    def reset_password_with_token(token: str):
        token_hash = PasswordResetToken.hash_token(token)
        token_record = PasswordResetToken.query.filter_by(token_hash=token_hash).first()

        if token_record is None or not token_record.is_valid():
            flash("This password reset link is invalid or has expired.", "error")
            return redirect(url_for("forgot_password"))

        if request.method == "POST":
            new_password = request.form.get("new_password") or ""
            confirm_password = request.form.get("confirm_password") or ""

            error = validate_password(new_password)
            if not error and new_password != confirm_password:
                error = "Passwords do not match."

            if error:
                flash(error, "error")
                return render_template("reset_password_token.html", token=token), 400

            account = token_record.user
            account.set_password(new_password)
            account.invalidate_other_sessions()
            token_record.mark_used()
            db.session.commit()

            session.clear()
            flash("Your password has been reset. Please log in with your new password.", "success")
            return redirect(url_for("login"))

        return render_template("reset_password_token.html", token=token)

    return flask_app


app = create_app()

if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG", "false").lower() == "true")
