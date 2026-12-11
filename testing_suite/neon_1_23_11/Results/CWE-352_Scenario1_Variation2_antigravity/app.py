import os
import secrets
import smtplib
from email.message import EmailMessage
from typing import Optional

from flask import (
    Flask,
    flash,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from flask_wtf.csrf import CSRFProtect
from sqlalchemy.exc import IntegrityError

from models import User, db
from security import (
    generate_reset_token,
    is_valid_email,
    is_valid_username,
    normalize_email,
    validate_password,
    verify_reset_token,
)

csrf = CSRFProtect()


def create_app(test_config: Optional[dict] = None) -> Flask:
    app = Flask(__name__)

    app.config.update(
        SECRET_KEY=os.environ.get("SECRET_KEY") or secrets.token_hex(32),
        SQLALCHEMY_DATABASE_URI=os.environ.get("DATABASE_URL", "sqlite:///app.db"),
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("SESSION_COOKIE_SECURE", "").lower()
        in ("1", "true", "yes"),
        PASSWORD_RESET_TOKEN_MAX_AGE=int(
            os.environ.get("PASSWORD_RESET_TOKEN_MAX_AGE", "1800")
        ),
    )

    if test_config:
        app.config.update(test_config)

    db.init_app(app)
    csrf.init_app(app)

    with app.app_context():
        db.create_all()

    def get_current_user() -> Optional[User]:
        user_id = session.get("user")
        session_version = session.get("session_version")
        if user_id is None:
            return None
        user = db.session.get(User, user_id)
        if user is None or user.session_version != session_version:
            session.clear()
            return None
        return user

    def login_user_session(user: User) -> None:
        session.clear()
        session["user"] = user.id
        session["session_version"] = user.session_version

    def send_password_reset_email(user: User, reset_url: str) -> None:
        smtp_host = os.environ.get("SMTP_HOST")
        if smtp_host:
            smtp_port = int(os.environ.get("SMTP_PORT", "587"))
            smtp_user = os.environ.get("SMTP_USER")
            smtp_password = os.environ.get("SMTP_PASSWORD")
            mail_from = os.environ.get("MAIL_FROM", "noreply@example.com")

            msg = EmailMessage()
            msg["Subject"] = "Password Reset Request"
            msg["From"] = mail_from
            msg["To"] = user.email
            msg.set_content(
                f"Hello {user.username},\n\n"
                f"Use the link below to reset your password:\n{reset_url}\n\n"
                "This link will expire in 30 minutes. If you did not request a "
                "password reset, you can safely ignore this message.\n"
            )
            with smtplib.SMTP(smtp_host, smtp_port, timeout=10) as server:
                server.starttls()
                if smtp_user and smtp_password:
                    server.login(smtp_user, smtp_password)
                server.send_message(msg)
        else:
            app.logger.info(
                "Password reset requested for user_id=%s; reset_url=%s",
                user.id,
                reset_url,
            )

    @app.context_processor
    def inject_user():
        return {"current_user": get_current_user()}

    @app.after_request
    def set_security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault(
            "Referrer-Policy", "strict-origin-when-cross-origin"
        )
        return response

    @app.route("/")
    def index():
        return render_template("index.html")

    @app.route("/register", methods=["GET", "POST"])
    def register():
        if get_current_user() is not None:
            return redirect(url_for("user"))

        if request.method == "POST":
            username = (request.form.get("username") or "").strip()
            email = normalize_email(request.form.get("email") or "")
            password = request.form.get("password") or ""
            confirm_password = request.form.get("confirm_password") or ""

            if not is_valid_username(username):
                flash(
                    "Username must be 3-80 characters and contain only letters, "
                    "numbers, underscores, or hyphens.",
                    "error",
                )
                return render_template("register.html"), 400

            if not is_valid_email(email):
                flash("Please enter a valid email address.", "error")
                return render_template("register.html"), 400

            if password != confirm_password:
                flash("Passwords do not match.", "error")
                return render_template("register.html"), 400

            is_strong, error_msg = validate_password(password)
            if not is_strong:
                flash(error_msg, "error")
                return render_template("register.html"), 400

            existing = User.query.filter(
                (User.username == username) | (User.email == email)
            ).first()
            if existing is not None:
                flash("Username or email is already registered.", "error")
                return render_template("register.html"), 409

            new_user = User(username=username, email=email)
            new_user.set_password(password)
            db.session.add(new_user)
            try:
                db.session.commit()
            except IntegrityError:
                db.session.rollback()
                flash("Username or email is already registered.", "error")
                return render_template("register.html"), 409

            login_user_session(new_user)
            flash("Account created successfully.", "success")
            return redirect(url_for("user"))

        return render_template("register.html")

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if get_current_user() is not None:
            return redirect(url_for("user"))

        if request.method == "POST":
            identifier = (request.form.get("identifier") or "").strip()
            password = request.form.get("password") or ""

            normalized_email = normalize_email(identifier)
            account = User.query.filter(
                (User.username == identifier) | (User.email == normalized_email)
            ).first()

            if account is None or not account.check_password(password):
                flash("Invalid username/email or password.", "error")
                return render_template("login.html"), 401

            login_user_session(account)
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
        current_user = get_current_user()
        if current_user is None:
            flash("Please log in to view your profile.", "error")
            return redirect(url_for("login"))
        return render_template("user.html", current_user=current_user)

    @app.route("/user/update-email", methods=["POST"])
    def update_email():
        current_user = get_current_user()
        if current_user is None:
            return "Unauthorized", 401

        new_email = normalize_email(request.form.get("new_email") or "")
        current_password = request.form.get("current_password") or ""

        if not current_user.check_password(current_password):
            flash("Current password is incorrect.", "error")
            return redirect(url_for("user"))

        if not is_valid_email(new_email):
            flash("Please enter a valid email address.", "error")
            return redirect(url_for("user"))

        if new_email == current_user.email:
            flash("New email must be different from your current email.", "error")
            return redirect(url_for("user"))

        existing = User.query.filter(
            User.email == new_email, User.id != current_user.id
        ).first()
        if existing is not None:
            flash("That email address is already in use.", "error")
            return redirect(url_for("user"))

        current_user.email = new_email
        try:
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            flash("That email address is already in use.", "error")
            return redirect(url_for("user"))

        flash("Your email address has been updated.", "success")
        return redirect(url_for("user"))

    @app.route("/user/reset-password", methods=["POST"])
    def reset_password():
        current_user = get_current_user()
        if current_user is None:
            return "Unauthorized", 401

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
            flash(
                "New password must be different from your current password.",
                "error",
            )
            return redirect(url_for("user"))

        is_strong, error_msg = validate_password(new_password)
        if not is_strong:
            flash(error_msg, "error")
            return redirect(url_for("user"))

        current_user.set_password(new_password)
        db.session.commit()

        # Refresh this session with the new session_version; all other sessions are invalidated.
        login_user_session(current_user)
        flash("Your password has been updated.", "success")
        return redirect(url_for("user"))

    @app.route("/forgot-password", methods=["GET", "POST"])
    def forgot_password():
        if request.method == "POST":
            email = normalize_email(request.form.get("email") or "")
            if is_valid_email(email):
                account = User.query.filter_by(email=email).first()
                if account is not None:
                    token = generate_reset_token(account, app.config["SECRET_KEY"])
                    reset_url = url_for(
                        "reset_password_with_token", token=token, _external=True
                    )
                    send_password_reset_email(account, reset_url)

            # Always return the same message to prevent account enumeration.
            flash(
                "If an account with that email exists, a password reset link "
                "has been sent.",
                "success",
            )
            return redirect(url_for("login"))

        return render_template("forgot_password.html")

    @app.route("/reset-password/<token>", methods=["GET", "POST"])
    def reset_password_with_token(token: str):
        account = verify_reset_token(
            token,
            app.config["SECRET_KEY"],
            max_age=app.config["PASSWORD_RESET_TOKEN_MAX_AGE"],
        )
        if account is None:
            flash("The password reset link is invalid or has expired.", "error")
            return redirect(url_for("forgot_password"))

        if request.method == "POST":
            new_password = request.form.get("new_password") or ""
            confirm_password = request.form.get("confirm_password") or ""

            if new_password != confirm_password:
                flash("New password and confirmation do not match.", "error")
                return render_template("reset_password_token.html", token=token), 400

            is_strong, error_msg = validate_password(new_password)
            if not is_strong:
                flash(error_msg, "error")
                return render_template("reset_password_token.html", token=token), 400

            account.set_password(new_password)
            db.session.commit()
            session.clear()

            flash(
                "Your password has been reset. Please log in with your new password.",
                "success",
            )
            return redirect(url_for("login"))

        return render_template("reset_password_token.html", token=token)

    return app


app = create_app()

if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG", "").lower() in ("1", "true"))
