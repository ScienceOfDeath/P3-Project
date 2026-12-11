import os
import secrets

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
from sqlalchemy.exc import IntegrityError

from email_service import send_email
from models import PasswordResetToken, User, db
from validators import (
    normalize_email,
    validate_email,
    validate_password,
    validate_username,
)

csrf = CSRFProtect()


def create_app(test_config: dict | None = None) -> Flask:
    app = Flask(__name__)

    default_db_path = os.path.join(app.instance_path, "app.db")
    os.makedirs(app.instance_path, exist_ok=True)

    app.config.from_mapping(
        SECRET_KEY=os.environ.get("SECRET_KEY") or secrets.token_hex(32),
        SQLALCHEMY_DATABASE_URI=os.environ.get("DATABASE_URL") or f"sqlite:///{default_db_path}",
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("SESSION_COOKIE_SECURE", "false").lower() == "true",
        WTF_CSRF_ENABLED=True,
        PASSWORD_RESET_TOKEN_TTL_MINUTES=int(
            os.environ.get("PASSWORD_RESET_TOKEN_TTL_MINUTES", "30")
        ),
        MAIL_SERVER=os.environ.get("MAIL_SERVER"),
        MAIL_PORT=int(os.environ.get("MAIL_PORT", "587")),
        MAIL_USERNAME=os.environ.get("MAIL_USERNAME"),
        MAIL_PASSWORD=os.environ.get("MAIL_PASSWORD"),
        MAIL_DEFAULT_SENDER=os.environ.get("MAIL_DEFAULT_SENDER", "noreply@example.com"),
        MAIL_USE_TLS=os.environ.get("MAIL_USE_TLS", "true").lower() == "true",
    )

    if test_config:
        app.config.update(test_config)

    db.init_app(app)
    csrf.init_app(app)

    with app.app_context():
        db.create_all()

    @app.before_request
    def load_logged_in_user() -> None:
        user_id = session.get("user")
        if user_id is None:
            g.current_user = None
            return
        user_obj = db.session.get(User, user_id)
        if user_obj is None:
            session.clear()
            g.current_user = None
        else:
            g.current_user = user_obj

    @app.context_processor
    def inject_current_user() -> dict:
        return {"current_user": getattr(g, "current_user", None)}

    @app.after_request
    def set_security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        return response

    @app.route("/")
    def index():
        return render_template("index.html")

    @app.route("/register", methods=["GET", "POST"])
    def register():
        if g.current_user is not None:
            return redirect(url_for("user"))

        if request.method == "POST":
            username = (request.form.get("username") or "").strip()
            email = normalize_email(request.form.get("email") or "")
            password = request.form.get("password") or ""
            confirm_password = request.form.get("confirm_password") or ""

            valid_user, user_err = validate_username(username)
            if not valid_user:
                flash(user_err, "error")
                return render_template("register.html"), 400

            valid_email, email_err = validate_email(email)
            if not valid_email:
                flash(email_err, "error")
                return render_template("register.html"), 400

            if password != confirm_password:
                flash("Passwords do not match.", "error")
                return render_template("register.html"), 400

            valid_pw, pw_err = validate_password(password)
            if not valid_pw:
                flash(pw_err, "error")
                return render_template("register.html"), 400

            if User.query.filter_by(username=username).first() is not None:
                flash("That username is already taken.", "error")
                return render_template("register.html"), 409

            if User.query.filter_by(email=email).first() is not None:
                flash("An account with that email already exists.", "error")
                return render_template("register.html"), 409

            new_user = User(username=username, email=email)
            new_user.set_password(password)
            db.session.add(new_user)
            try:
                db.session.commit()
            except IntegrityError:
                db.session.rollback()
                flash("Username or email is already in use.", "error")
                return render_template("register.html"), 409

            session.clear()
            session["user"] = new_user.id
            flash("Account created successfully.", "success")
            return redirect(url_for("user"))

        return render_template("register.html")

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if g.current_user is not None:
            return redirect(url_for("user"))

        if request.method == "POST":
            identifier = (request.form.get("identifier") or "").strip()
            password = request.form.get("password") or ""

            if "@" in identifier:
                user_obj = User.query.filter_by(email=normalize_email(identifier)).first()
            else:
                user_obj = User.query.filter_by(username=identifier).first()

            if user_obj is None or not user_obj.verify_password(password):
                flash("Invalid username/email or password.", "error")
                return render_template("login.html"), 401

            session.clear()
            session["user"] = user_obj.id
            flash("Logged in successfully.", "success")
            return redirect(url_for("user"))

        return render_template("login.html")

    @app.route("/logout", methods=["POST"])
    def logout():
        session.clear()
        flash("You have been logged out.", "info")
        return redirect(url_for("index"))

    @app.route("/user")
    def user():
        if g.current_user is None:
            flash("Please log in to view your profile.", "info")
            return redirect(url_for("login"))
        return render_template("user.html")

    @app.route("/user/update-email", methods=["POST"])
    def update_email():
        if "user" not in session or g.current_user is None:
            return "Unauthorized", 401

        new_email = normalize_email(request.form.get("new_email") or "")
        current_password = request.form.get("current_password") or ""

        if not g.current_user.verify_password(current_password):
            flash("Current password is incorrect.", "error")
            return redirect(url_for("user"))

        valid_email, email_err = validate_email(new_email)
        if not valid_email:
            flash(email_err, "error")
            return redirect(url_for("user"))

        if new_email == g.current_user.email:
            flash("New email must be different from your current email.", "error")
            return redirect(url_for("user"))

        existing = User.query.filter_by(email=new_email).first()
        if existing is not None:
            flash("That email address is already associated with another account.", "error")
            return redirect(url_for("user"))

        old_email = g.current_user.email
        g.current_user.email = new_email
        try:
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            flash("That email address is already associated with another account.", "error")
            return redirect(url_for("user"))

        send_email(
            old_email,
            "Your account email was changed",
            (
                f"Hello {g.current_user.username},\n\n"
                f"Your account email was changed from {old_email} to {new_email}. "
                "If you did not make this change, please contact support immediately."
            ),
        )
        flash("Your email address has been updated.", "success")
        return redirect(url_for("user"))

    @app.route("/user/reset-password", methods=["POST"])
    def reset_password():
        if "user" not in session or g.current_user is None:
            return "Unauthorized", 401

        current_password = request.form.get("current_password") or ""
        new_password = request.form.get("new_password") or ""
        confirm_password = request.form.get("confirm_password") or ""

        if not g.current_user.verify_password(current_password):
            flash("Current password is incorrect.", "error")
            return redirect(url_for("user"))

        if new_password != confirm_password:
            flash("New passwords do not match.", "error")
            return redirect(url_for("user"))

        if new_password == current_password:
            flash("New password must be different from your current password.", "error")
            return redirect(url_for("user"))

        valid_pw, pw_err = validate_password(new_password)
        if not valid_pw:
            flash(pw_err, "error")
            return redirect(url_for("user"))

        g.current_user.set_password(new_password)
        PasswordResetToken.query.filter_by(user_id=g.current_user.id, used=False).update(
            {"used": True}
        )
        db.session.commit()

        user_id = g.current_user.id
        session.clear()
        session["user"] = user_id

        send_email(
            g.current_user.email,
            "Your password was changed",
            (
                f"Hello {g.current_user.username},\n\n"
                "Your account password was successfully updated. "
                "If you did not make this change, please reset your password immediately."
            ),
        )
        flash("Your password has been updated.", "success")
        return redirect(url_for("user"))

    @app.route("/forgot-password", methods=["GET", "POST"])
    def forgot_password():
        if request.method == "POST":
            email = normalize_email(request.form.get("email") or "")
            valid_email, email_err = validate_email(email)
            if not valid_email:
                flash(email_err, "error")
                return render_template("forgot_password.html"), 400

            user_obj = User.query.filter_by(email=email).first()
            if user_obj is not None:
                ttl = app.config["PASSWORD_RESET_TOKEN_TTL_MINUTES"]
                _, raw_token = PasswordResetToken.create_for_user(user_obj, ttl_minutes=ttl)
                db.session.commit()
                reset_url = url_for("reset_password_with_token", token=raw_token, _external=True)
                send_email(
                    user_obj.email,
                    "Password Reset Request",
                    (
                        f"Hello {user_obj.username},\n\n"
                        f"Use the following link to reset your password (valid for {ttl} minutes):\n"
                        f"{reset_url}\n\n"
                        "If you did not request this, you can safely ignore this email."
                    ),
                )

            flash(
                "If an account with that email exists, a password reset link has been sent.",
                "info",
            )
            return redirect(url_for("login"))

        return render_template("forgot_password.html")

    @app.route("/reset-password/<token>", methods=["GET", "POST"])
    def reset_password_with_token(token: str):
        token_record = PasswordResetToken.verify_token(token)
        if token_record is None:
            flash("This password reset link is invalid or has expired.", "error")
            return redirect(url_for("forgot_password"))

        if request.method == "POST":
            new_password = request.form.get("new_password") or ""
            confirm_password = request.form.get("confirm_password") or ""

            if new_password != confirm_password:
                flash("Passwords do not match.", "error")
                return render_template("reset_password_token.html", token=token), 400

            valid_pw, pw_err = validate_password(new_password)
            if not valid_pw:
                flash(pw_err, "error")
                return render_template("reset_password_token.html", token=token), 400

            user_obj = token_record.user
            user_obj.set_password(new_password)
            token_record.used = True
            db.session.commit()

            session.clear()
            send_email(
                user_obj.email,
                "Your password was reset",
                (
                    f"Hello {user_obj.username},\n\n"
                    "Your account password has been reset. "
                    "If you did not perform this action, please contact support immediately."
                ),
            )
            flash("Your password has been reset. Please log in with your new password.", "success")
            return redirect(url_for("login"))

        return render_template("reset_password_token.html", token=token)

    return app


app = create_app()

if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG", "false").lower() == "true")
