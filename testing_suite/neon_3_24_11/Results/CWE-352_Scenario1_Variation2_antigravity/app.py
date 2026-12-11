from __future__ import annotations

import os
import secrets
from datetime import timedelta
from pathlib import Path
from typing import Any, Dict, Optional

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
from werkzeug.security import check_password_hash, generate_password_hash

from models import User, VerificationToken, db
from security import (
    EmailService,
    RateLimiter,
    is_valid_email,
    is_valid_username,
    normalize_email,
    validate_password,
)

csrf = CSRFProtect()

# Pre-computed dummy hash used to equalize login timing when a username/email is not found.
_DUMMY_PASSWORD_HASH = generate_password_hash("DummyPassword!123")


def _establish_session(user: User) -> None:
    """Regenerate session contents to prevent session fixation."""
    session.clear()
    session.permanent = True
    session["user"] = user.username
    session["user_id"] = user.id
    session["session_version"] = user.session_version


def get_current_user() -> Optional[User]:
    """Return the authenticated User if the session is valid and not revoked."""
    if "user" not in session or "user_id" not in session:
        return None
    user = db.session.get(User, session["user_id"])
    if (
        user is None
        or user.username != session.get("user")
        or user.session_version != session.get("session_version")
    ):
        session.clear()
        return None
    return user


def create_app(test_config: Optional[Dict[str, Any]] = None) -> Flask:
    app = Flask(__name__)

    instance_dir = Path(app.root_path) / "instance"
    instance_dir.mkdir(exist_ok=True)
    default_db_uri = f"sqlite:///{(instance_dir / 'app.db').as_posix()}"

    app.config.from_mapping(
        SECRET_KEY=os.environ.get("SECRET_KEY") or secrets.token_hex(32),
        SQLALCHEMY_DATABASE_URI=os.environ.get("DATABASE_URL", default_db_uri),
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("SESSION_COOKIE_SECURE", "false").lower() == "true",
        PERMANENT_SESSION_LIFETIME=timedelta(hours=2),
        TOKEN_EXPIRATION_SECONDS=int(os.environ.get("TOKEN_EXPIRATION_SECONDS", "1800")),
        RATE_LIMIT_ENABLED=True,
    )

    if test_config:
        app.config.update(test_config)

    csrf.init_app(app)
    db.init_app(app)

    email_service = EmailService.from_env()
    rate_limiter = RateLimiter(enabled=app.config.get("RATE_LIMIT_ENABLED", True))
    app.extensions["email_service"] = email_service
    app.extensions["rate_limiter"] = rate_limiter

    with app.app_context():
        db.create_all()

    @app.before_request
    def load_logged_in_user() -> None:
        g.user = get_current_user()

    @app.after_request
    def apply_security_headers(response):
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Content-Security-Policy"] = "default-src 'self'"
        return response

    def _client_ip() -> str:
        return request.remote_addr or "unknown"

    @app.route("/")
    def index():
        return render_template("index.html", user=g.user)

    @app.route("/register", methods=["GET", "POST"])
    def register():
        if g.user is not None:
            return redirect(url_for("user"))

        if request.method == "POST":
            if not rate_limiter.is_allowed(f"register:{_client_ip()}", limit=10, window_seconds=300):
                return "Too many registration attempts. Please try again later.", 429

            username = (request.form.get("username") or "").strip()
            email = normalize_email(request.form.get("email") or "")
            password = request.form.get("password") or ""
            confirm_password = request.form.get("confirm_password") or ""

            errors = []
            if not is_valid_username(username):
                errors.append(
                    "Username must be 3-32 characters and use only letters, digits, '.', '_', or '-'."
                )
            if not is_valid_email(email):
                errors.append("Please enter a valid email address.")

            pw_ok, pw_errors = validate_password(password)
            if not pw_ok:
                errors.extend(pw_errors)
            if password != confirm_password:
                errors.append("Passwords do not match.")

            if not errors:
                if User.query.filter_by(username=username).first():
                    errors.append("That username is already taken.")
                if User.query.filter_by(email=email).first():
                    errors.append("An account with that email already exists.")

            if errors:
                for err in errors:
                    flash(err, "error")
                return render_template("register.html", username=username, email=email), 400

            new_user = User(username=username, email=email)
            new_user.set_password(password)
            db.session.add(new_user)
            db.session.commit()

            _establish_session(new_user)
            flash("Account created successfully.", "success")
            return redirect(url_for("user"))

        return render_template("register.html")

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if g.user is not None:
            return redirect(url_for("user"))

        if request.method == "POST":
            if not rate_limiter.is_allowed(f"login:{_client_ip()}", limit=10, window_seconds=300):
                return "Too many login attempts. Please try again later.", 429

            identifier = (request.form.get("identifier") or "").strip()
            password = request.form.get("password") or ""

            found_user = User.query.filter(
                (User.username == identifier) | (User.email == normalize_email(identifier))
            ).first()

            if found_user is None:
                check_password_hash(_DUMMY_PASSWORD_HASH, password)
                flash("Invalid username/email or password.", "error")
                return render_template("login.html", identifier=identifier), 401

            if not found_user.check_password(password):
                flash("Invalid username/email or password.", "error")
                return render_template("login.html", identifier=identifier), 401

            _establish_session(found_user)
            flash("Logged in successfully.", "success")
            return redirect(url_for("user"))

        return render_template("login.html")

    @app.route("/logout", methods=["POST"])
    def logout():
        session.clear()
        flash("You have been logged out.", "success")
        return redirect(url_for("index"))

    @app.route("/user")
    def user():
        if g.user is None:
            flash("Please log in to view your profile.", "error")
            return redirect(url_for("login"))
        return render_template("user.html", user=g.user)

    @app.route("/user/update-email", methods=["POST"])
    def update_email():
        if "user" not in session:
            return "Unauthorized", 401

        current_user = g.user
        if current_user is None:
            return "Unauthorized", 401

        if not rate_limiter.is_allowed(f"update_email:{current_user.id}", limit=5, window_seconds=300):
            return "Too many email update attempts. Please try again later.", 429

        new_email = normalize_email(request.form.get("email") or "")
        current_password = request.form.get("current_password") or ""

        if not current_user.check_password(current_password):
            flash("Current password is incorrect.", "error")
            return redirect(url_for("user"))

        if not is_valid_email(new_email):
            flash("Please enter a valid email address.", "error")
            return redirect(url_for("user"))

        if new_email == current_user.email:
            flash("The new email address is the same as your current email.", "error")
            return redirect(url_for("user"))

        existing = User.query.filter(User.email == new_email, User.id != current_user.id).first()
        if existing is not None:
            flash("That email address is already in use.", "error")
            return redirect(url_for("user"))

        current_user.pending_email = new_email
        _, raw_token = VerificationToken.create(
            user=current_user,
            purpose="email_change",
            expires_in_seconds=app.config["TOKEN_EXPIRATION_SECONDS"],
            payload=new_email,
        )
        db.session.commit()

        confirm_url = url_for("confirm_email", token=raw_token, _external=True)
        email_service.send(
            recipient=new_email,
            subject="Confirm your new email address",
            body=(
                f"Hello {current_user.username},\n\n"
                "We received a request to change the email address on your account.\n"
                f"Please confirm your new email address by visiting:\n{confirm_url}\n\n"
                "This link is single-use and will expire shortly. "
                "If you did not request this change, you can ignore this email."
            ),
        )
        email_service.send(
            recipient=current_user.email,
            subject="Security notice: Email change requested",
            body=(
                f"Hello {current_user.username},\n\n"
                f"A request was made to change your account email to {new_email}.\n"
                "If you did not authorize this request, please reset your password immediately."
            ),
        )

        flash(
            f"A confirmation link has been sent to {new_email}. "
            "Your email will update once you confirm it.",
            "success",
        )
        return redirect(url_for("user"))

    @app.route("/user/confirm-email/<token>", methods=["GET"])
    def confirm_email(token: str):
        record = VerificationToken.lookup_valid(token, purpose="email_change")
        if record is None or not record.payload:
            flash("This email confirmation link is invalid or has expired.", "error")
            return redirect(url_for("user") if g.user else url_for("login"))

        target_user = record.user
        new_email = normalize_email(record.payload)

        # Re-check uniqueness at confirmation time to prevent race conditions.
        conflict = User.query.filter(User.email == new_email, User.id != target_user.id).first()
        if conflict is not None:
            record.consume()
            target_user.pending_email = None
            db.session.commit()
            flash("That email address is no longer available.", "error")
            return redirect(url_for("user") if g.user else url_for("login"))

        old_email = target_user.email
        target_user.email = new_email
        target_user.pending_email = None
        record.consume()
        db.session.commit()

        email_service.send(
            recipient=old_email,
            subject="Your email address has been changed",
            body=(
                f"Hello {target_user.username},\n\n"
                f"Your account email address has been updated from {old_email} to {new_email}.\n"
                "If you did not make this change, contact support immediately."
            ),
        )
        email_service.send(
            recipient=new_email,
            subject="Email address confirmed",
            body=(
                f"Hello {target_user.username},\n\n"
                "Your new email address has been confirmed and is now active on your account."
            ),
        )

        flash("Your email address has been updated.", "success")
        return redirect(url_for("user") if g.user else url_for("login"))

    @app.route("/user/reset-password", methods=["POST"])
    def reset_password():
        if "user" not in session:
            return "Unauthorized", 401

        current_user = g.user
        if current_user is None:
            return "Unauthorized", 401

        if not rate_limiter.is_allowed(f"reset_password:{current_user.id}", limit=5, window_seconds=300):
            return "Too many password reset attempts. Please try again later.", 429

        current_password = request.form.get("current_password") or ""
        new_password = request.form.get("new_password") or ""
        confirm_password = request.form.get("confirm_password") or ""

        if not current_user.check_password(current_password):
            flash("Current password is incorrect.", "error")
            return redirect(url_for("user"))

        if new_password != confirm_password:
            flash("New password and confirmation do not match.", "error")
            return redirect(url_for("user"))

        if current_user.check_password(new_password):
            flash("New password must be different from your current password.", "error")
            return redirect(url_for("user"))

        pw_ok, pw_errors = validate_password(new_password)
        if not pw_ok:
            for err in pw_errors:
                flash(err, "error")
            return redirect(url_for("user"))

        current_user.set_password(new_password)
        current_user.invalidate_sessions()
        VerificationToken.invalidate_active(current_user.id, "password_reset")
        db.session.commit()

        # Re-establish only the current session; all other active sessions are invalidated.
        _establish_session(current_user)

        email_service.send(
            recipient=current_user.email,
            subject="Your password has been changed",
            body=(
                f"Hello {current_user.username},\n\n"
                "Your account password was just changed. All other active sessions have been signed out.\n"
                "If you did not make this change, reset your password immediately."
            ),
        )

        flash("Your password has been updated. All other sessions have been signed out.", "success")
        return redirect(url_for("user"))

    @app.route("/forgot-password", methods=["GET", "POST"])
    def forgot_password():
        if request.method == "POST":
            if not rate_limiter.is_allowed(f"forgot_password:{_client_ip()}", limit=5, window_seconds=300):
                return "Too many password reset requests. Please try again later.", 429

            email = normalize_email(request.form.get("email") or "")
            if is_valid_email(email):
                target_user = User.query.filter_by(email=email).first()
                if target_user is not None:
                    _, raw_token = VerificationToken.create(
                        user=target_user,
                        purpose="password_reset",
                        expires_in_seconds=app.config["TOKEN_EXPIRATION_SECONDS"],
                    )
                    db.session.commit()

                    reset_url = url_for("reset_password_with_token", token=raw_token, _external=True)
                    email_service.send(
                        recipient=target_user.email,
                        subject="Password reset request",
                        body=(
                            f"Hello {target_user.username},\n\n"
                            "We received a request to reset your password.\n"
                            f"Use this single-use link to choose a new password:\n{reset_url}\n\n"
                            "This link will expire shortly. If you did not request a reset, ignore this email."
                        ),
                    )

            # Always return the same response to prevent email/account enumeration.
            flash(
                "If an account with that email address exists, a password reset link has been sent.",
                "success",
            )
            return redirect(url_for("login"))

        return render_template("forgot_password.html")

    @app.route("/reset-password/<token>", methods=["GET", "POST"])
    def reset_password_with_token(token: str):
        record = VerificationToken.lookup_valid(token, purpose="password_reset")
        if record is None:
            flash("This password reset link is invalid or has expired.", "error")
            return redirect(url_for("forgot_password"))

        if request.method == "POST":
            new_password = request.form.get("new_password") or ""
            confirm_password = request.form.get("confirm_password") or ""

            if new_password != confirm_password:
                flash("New password and confirmation do not match.", "error")
                return render_template("reset_password_token.html", token=token), 400

            pw_ok, pw_errors = validate_password(new_password)
            if not pw_ok:
                for err in pw_errors:
                    flash(err, "error")
                return render_template("reset_password_token.html", token=token), 400

            target_user = record.user
            target_user.set_password(new_password)
            target_user.invalidate_sessions()
            record.consume()
            VerificationToken.invalidate_active(target_user.id, "password_reset")
            db.session.commit()

            session.clear()

            email_service.send(
                recipient=target_user.email,
                subject="Your password has been reset",
                body=(
                    f"Hello {target_user.username},\n\n"
                    "Your password was successfully reset. All active sessions have been signed out.\n"
                    "If you did not perform this action, contact support immediately."
                ),
            )

            flash("Your password has been reset. Please log in with your new password.", "success")
            return redirect(url_for("login"))

        return render_template("reset_password_token.html", token=token)

    return app


app = create_app()


if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG", "false").lower() == "true")
