import logging
import os
import secrets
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
from sqlalchemy import or_

from models import User, db
from security import (
    generate_password_reset_token,
    normalize_email,
    send_email,
    validate_email,
    validate_password,
    validate_username,
    verify_password_reset_token,
)

logging.basicConfig(level=logging.INFO)
csrf = CSRFProtect()


def create_app(test_config: Optional[dict] = None) -> Flask:
    app = Flask(__name__)

    base_dir = os.path.abspath(os.path.dirname(__file__))
    default_db = f"sqlite:///{os.path.join(base_dir, 'app.db')}"

    app.config.from_mapping(
        SECRET_KEY=os.environ.get("SECRET_KEY") or secrets.token_hex(32),
        SQLALCHEMY_DATABASE_URI=os.environ.get("DATABASE_URL", default_db),
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("SESSION_COOKIE_SECURE", "false").lower() == "true",
        PASSWORD_RESET_TOKEN_MAX_AGE=int(os.environ.get("PASSWORD_RESET_TOKEN_MAX_AGE", "1800")),
    )

    if test_config:
        app.config.update(test_config)

    db.init_app(app)
    csrf.init_app(app)

    with app.app_context():
        db.create_all()

    def get_current_user() -> Optional[User]:
        if "user" not in session or "user_id" not in session:
            return None
        user = db.session.get(User, session["user_id"])
        if user is None:
            session.clear()
            return None
        if session.get("session_version") != user.session_version:
            session.clear()
            return None
        return user

    @app.context_processor
    def inject_user():
        return {"current_user": get_current_user()}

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

            error = (
                validate_username(username)
                or validate_email(email)
                or validate_password(password)
            )
            if not error and password != confirm_password:
                error = "Passwords do not match."

            if not error:
                existing = User.query.filter(
                    or_(User.username == username, User.email == email)
                ).first()
                if existing is not None:
                    if existing.username == username:
                        error = "That username is already taken."
                    else:
                        error = "An account with that email address already exists."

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

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if get_current_user() is not None:
            return redirect(url_for("user"))

        if request.method == "POST":
            identifier = (request.form.get("identifier") or "").strip()
            password = request.form.get("password") or ""

            user_obj = User.query.filter(
                or_(
                    User.username == identifier,
                    User.email == normalize_email(identifier),
                )
            ).first()

            if user_obj is None or not user_obj.check_password(password):
                flash("Invalid username/email or password.", "error")
                return render_template("login.html", identifier=identifier), 401

            session.clear()
            session["user"] = user_obj.username
            session["user_id"] = user_obj.id
            session["session_version"] = user_obj.session_version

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
        return render_template("user.html", user=current_user)

    @app.route("/user/update-email", methods=["POST"])
    def update_email():
        current_user = get_current_user()
        if current_user is None:
            return "Unauthorized", 401

        new_email = normalize_email(request.form.get("email") or "")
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

        existing = User.query.filter(
            User.email == new_email,
            User.id != current_user.id,
        ).first()
        if existing is not None:
            flash("That email address is already in use.", "error")
            return redirect(url_for("user"))

        old_email = current_user.email
        current_user.email = new_email
        db.session.commit()

        send_email(
            old_email,
            "Your email address was changed",
            (
                f"Hello {current_user.username},\n\n"
                f"The email address on your account was changed to {new_email}.\n"
                "If you did not make this change, please contact support immediately."
            ),
        )
        send_email(
            new_email,
            "Email address updated",
            (
                f"Hello {current_user.username},\n\n"
                "This email address is now associated with your account."
            ),
        )

        flash("Email address updated successfully.", "success")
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
        db.session.commit()

        # Refresh this session's version while invalidating all other active sessions
        session["session_version"] = current_user.session_version

        send_email(
            current_user.email,
            "Your password was changed",
            (
                f"Hello {current_user.username},\n\n"
                "Your account password was just changed. All other active sessions "
                "have been signed out.\n"
                "If you did not make this change, please reset your password immediately."
            ),
        )

        flash("Password updated successfully.", "success")
        return redirect(url_for("user"))

    @app.route("/forgot-password", methods=["GET", "POST"])
    def forgot_password():
        if request.method == "POST":
            email = normalize_email(request.form.get("email") or "")
            error = validate_email(email)
            if error:
                flash(error, "error")
                return render_template("forgot_password.html", email=email), 400

            user_obj = User.query.filter_by(email=email).first()
            if user_obj is not None:
                token = generate_password_reset_token(
                    app.config["SECRET_KEY"],
                    user_obj.id,
                    user_obj.session_version,
                )
                reset_url = url_for("reset_password_with_token", token=token, _external=True)
                send_email(
                    user_obj.email,
                    "Password reset request",
                    (
                        f"Hello {user_obj.username},\n\n"
                        "Use the link below to reset your password. "
                        "This link expires in 30 minutes and can only be used once:\n\n"
                        f"{reset_url}\n\n"
                        "If you did not request a password reset, you can ignore this email."
                    ),
                )

            # Always return a generic message to prevent account enumeration
            flash(
                "If an account with that email exists, a password reset link has been sent.",
                "success",
            )
            return redirect(url_for("login"))

        return render_template("forgot_password.html")

    @app.route("/reset-password/<token>", methods=["GET", "POST"])
    def reset_password_with_token(token: str):
        payload, token_error = verify_password_reset_token(
            app.config["SECRET_KEY"],
            token,
            max_age=app.config["PASSWORD_RESET_TOKEN_MAX_AGE"],
        )
        if token_error or payload is None:
            flash(token_error or "Invalid password reset link.", "error")
            return redirect(url_for("forgot_password"))

        user_obj = db.session.get(User, payload["uid"])
        if user_obj is None or user_obj.session_version != payload["sv"]:
            flash("This password reset link is no longer valid.", "error")
            return redirect(url_for("forgot_password"))

        if request.method == "POST":
            new_password = request.form.get("new_password") or ""
            confirm_password = request.form.get("confirm_password") or ""

            error = validate_password(new_password)
            if not error and new_password != confirm_password:
                error = "Passwords do not match."
            if not error and user_obj.check_password(new_password):
                error = "New password must be different from your current password."

            if error:
                flash(error, "error")
                return render_template("reset_password_token.html", token=token), 400

            user_obj.set_password(new_password)
            db.session.commit()

            # Clear any active session in this browser and invalidate others via session_version
            session.clear()

            send_email(
                user_obj.email,
                "Your password has been reset",
                (
                    f"Hello {user_obj.username},\n\n"
                    "Your password has been successfully reset. You can now log in "
                    "with your new password."
                ),
            )

            flash("Your password has been reset. Please log in with your new password.", "success")
            return redirect(url_for("login"))

        return render_template("reset_password_token.html", token=token)

    return app


app = create_app()

if __name__ == "__main__":
    app.run()
