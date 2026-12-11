import hmac
import logging

from flask import (
    Flask,
    abort,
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

from config import Config
from mailer import mailer
from models import ActionToken, User, db, utcnow
from security import (
    RateLimiter,
    is_safe_redirect_url,
    normalize_email,
    validate_email,
    validate_password,
    validate_username,
)

logging.basicConfig(level=logging.INFO)

csrf = CSRFProtect()
login_manager = LoginManager()
login_manager.login_view = "login"
login_manager.login_message = "Please log in to access this page."
login_manager.login_message_category = "info"
login_manager.session_protection = "strong"

rate_limiter = RateLimiter()


@login_manager.user_loader
def load_user(user_id: str) -> User | None:
    if not user_id or ":" not in user_id:
        return None
    uid_str, token = user_id.split(":", 1)
    if not uid_str.isdigit():
        return None
    user = db.session.get(User, int(uid_str))
    if user and user.is_active and hmac.compare_digest(user.session_token, token):
        return user
    return None


def _check_rate_limit(app: Flask, action: str) -> bool:
    if not app.config.get("RATELIMIT_ENABLED", True):
        return True
    client_ip = request.remote_addr or "unknown"
    key = f"{action}:{client_ip}"
    return rate_limiter.is_allowed(
        key,
        max_requests=app.config["RATELIMIT_MAX_REQUESTS"],
        window_seconds=app.config["RATELIMIT_WINDOW_SECONDS"],
    )


def create_app(config_class: type = Config) -> Flask:
    app = Flask(__name__)
    app.config.from_object(config_class)

    db.init_app(app)
    csrf.init_app(app)
    login_manager.init_app(app)

    with app.app_context():
        db.create_all()

    @app.after_request
    def add_security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        if current_user.is_authenticated or request.endpoint in {
            "login",
            "register",
            "forgot_password",
            "reset_password_with_token",
            "confirm_email",
        }:
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.route("/")
    def index():
        return render_template("index.html")

    @app.route("/register", methods=["GET", "POST"])
    def register():
        if current_user.is_authenticated:
            return redirect(url_for("user"))

        if request.method == "POST":
            if not _check_rate_limit(app, "register"):
                abort(429, description="Too many requests. Please try again later.")

            username = (request.form.get("username") or "").strip()
            email = normalize_email(request.form.get("email", ""))
            password = request.form.get("password") or ""
            confirm_password = request.form.get("confirm_password") or ""

            valid_user, err = validate_username(username)
            if not valid_user:
                flash(err, "error")
                return render_template("register.html", username=username, email=email), 400

            valid_mail, err = validate_email(email)
            if not valid_mail:
                flash(err, "error")
                return render_template("register.html", username=username, email=email), 400

            valid_pw, err = validate_password(password)
            if not valid_pw:
                flash(err, "error")
                return render_template("register.html", username=username, email=email), 400

            if password != confirm_password:
                flash("Passwords do not match.", "error")
                return render_template("register.html", username=username, email=email), 400

            if User.query.filter_by(username=username).first():
                flash("That username is already taken.", "error")
                return render_template("register.html", username=username, email=email), 409

            if User.query.filter_by(email=email).first():
                flash("An account with that email address already exists.", "error")
                return render_template("register.html", username=username, email=email), 409

            new_user = User(username=username, email=email)
            new_user.set_password(password)
            db.session.add(new_user)
            db.session.commit()

            login_user(new_user)
            flash("Account created successfully. Welcome!", "success")
            return redirect(url_for("user"))

        return render_template("register.html")

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if current_user.is_authenticated:
            return redirect(url_for("user"))

        if request.method == "POST":
            if not _check_rate_limit(app, "login"):
                abort(429, description="Too many login attempts. Please try again later.")

            identifier = (request.form.get("identifier") or "").strip()
            password = request.form.get("password") or ""

            user_obj = User.query.filter(
                (User.email == normalize_email(identifier))
                | (User.username == identifier)
            ).first()

            if user_obj is None or not user_obj.is_active or not user_obj.verify_password(password):
                flash("Invalid credentials. Please try again.", "error")
                return render_template("login.html", identifier=identifier), 401

            login_user(user_obj)
            flash("Logged in successfully.", "success")

            next_url = request.args.get("next") or request.form.get("next")
            if is_safe_redirect_url(next_url):
                return redirect(next_url)
            return redirect(url_for("user"))

        return render_template("login.html")

    @app.route("/logout", methods=["POST"])
    @login_required
    def logout():
        logout_user()
        flash("You have been logged out.", "info")
        return redirect(url_for("index"))

    @app.route("/user")
    @login_required
    def user():
        return render_template("user.html")

    @app.route("/user/update-email", methods=["GET", "POST"])
    @login_required
    def update_mail():
        if request.method == "GET":
            return redirect(url_for("user"))

        if not _check_rate_limit(app, "update_email"):
            abort(429, description="Too many email change requests. Please try again later.")

        current_password = request.form.get("current_password") or ""
        new_email = normalize_email(request.form.get("new_email", ""))

        if not current_user.verify_password(current_password):
            flash("Current password is incorrect.", "error")
            return redirect(url_for("user"))

        valid_mail, err = validate_email(new_email)
        if not valid_mail:
            flash(err, "error")
            return redirect(url_for("user"))

        if new_email == current_user.email:
            flash("New email address must be different from your current email.", "error")
            return redirect(url_for("user"))

        existing = User.query.filter_by(email=new_email).first()
        if existing is not None:
            flash("That email address is already associated with another account.", "error")
            return redirect(url_for("user"))

        current_user.pending_email = new_email
        raw_token = ActionToken.create_token(
            user=current_user,
            purpose=ActionToken.PURPOSE_EMAIL_CHANGE,
            ttl_seconds=app.config["EMAIL_CHANGE_TOKEN_TTL"],
            target_email=new_email,
        )
        db.session.commit()

        confirm_url = url_for("confirm_email", token=raw_token, _external=True)
        mailer.send(
            recipient=new_email,
            subject="Confirm your new email address",
            body=(
                f"Hello {current_user.username},\n\n"
                f"Please confirm that you want to change your account email to {new_email} "
                f"by opening the link below:\n\n"
                f"{confirm_url}\n\n"
                f"This link expires in {app.config['EMAIL_CHANGE_TOKEN_TTL'] // 60} minutes. "
                f"If you did not request this change, you can safely ignore this message."
            ),
        )
        mailer.send(
            recipient=current_user.email,
            subject="Email change requested for your account",
            body=(
                f"Hello {current_user.username},\n\n"
                f"A request was made to change your email address to {new_email}. "
                f"If this was not you, please change your password immediately."
            ),
        )

        flash(
            f"A confirmation link has been sent to {new_email}. "
            "Your email will be updated once confirmed.",
            "info",
        )
        return redirect(url_for("user"))

    @app.route("/user/confirm-email/<token>", methods=["GET", "POST"])
    def confirm_email(token: str):
        record = ActionToken.get_valid(token, ActionToken.PURPOSE_EMAIL_CHANGE)
        if record is None or not record.target_email:
            flash("This email confirmation link is invalid or has expired.", "error")
            return redirect(url_for("user") if current_user.is_authenticated else url_for("login"))

        if request.method == "GET":
            return render_template(
                "confirm_email.html",
                token=token,
                target_email=record.target_email,
                username=record.user.username,
            )

        target_email = record.target_email
        account = record.user

        conflict = User.query.filter(
            User.email == target_email, User.id != account.id
        ).first()
        if conflict is not None:
            record.mark_used()
            account.pending_email = None
            db.session.commit()
            flash("That email address is no longer available.", "error")
            return redirect(url_for("user") if current_user.is_authenticated else url_for("login"))

        old_email = account.email
        account.email = target_email
        account.pending_email = None
        record.mark_used()
        db.session.commit()

        mailer.send(
            recipient=old_email,
            subject="Your email address has been changed",
            body=(
                f"Hello {account.username},\n\n"
                f"Your account email address has been changed from {old_email} to {target_email}."
            ),
        )

        flash("Your email address has been updated successfully.", "success")
        return redirect(url_for("user") if current_user.is_authenticated else url_for("login"))

    @app.route("/user/reset-password", methods=["GET", "POST"])
    @login_required
    def reset_password():
        if request.method == "GET":
            return redirect(url_for("user"))

        if not _check_rate_limit(app, "reset_password"):
            abort(429, description="Too many password reset requests. Please try again later.")

        current_password = request.form.get("current_password") or ""
        new_password = request.form.get("new_password") or ""
        confirm_password = request.form.get("confirm_password") or ""

        if not current_user.verify_password(current_password):
            flash("Current password is incorrect.", "error")
            return redirect(url_for("user"))

        valid_pw, err = validate_password(new_password)
        if not valid_pw:
            flash(err, "error")
            return redirect(url_for("user"))

        if new_password != confirm_password:
            flash("New passwords do not match.", "error")
            return redirect(url_for("user"))

        if current_user.verify_password(new_password):
            flash("New password must be different from your current password.", "error")
            return redirect(url_for("user"))

        account = current_user._get_current_object()
        account.set_password(new_password)
        account.rotate_session_token()
        ActionToken.query.filter_by(
            user_id=account.id,
            purpose=ActionToken.PURPOSE_PASSWORD_RESET,
            used_at=None,
        ).update({"used_at": utcnow()})
        db.session.commit()

        # Re-authenticate this session with the rotated session token; all other sessions are invalidated
        login_user(account)

        mailer.send(
            recipient=account.email,
            subject="Your password has been changed",
            body=(
                f"Hello {account.username},\n\n"
                "Your password was just changed. All other active sessions have been signed out. "
                "If you did not make this change, reset your password immediately."
            ),
        )

        flash("Password updated successfully. Other active sessions have been signed out.", "success")
        return redirect(url_for("user"))

    @app.route("/forgot-password", methods=["GET", "POST"])
    def forgot_password():
        if request.method == "POST":
            if not _check_rate_limit(app, "forgot_password"):
                abort(429, description="Too many password reset requests. Please try again later.")

            email = normalize_email(request.form.get("email", ""))
            valid_mail, err = validate_email(email)
            if not valid_mail:
                flash(err, "error")
                return render_template("forgot_password.html", email=email), 400

            account = User.query.filter_by(email=email, is_active=True).first()
            if account is not None:
                raw_token = ActionToken.create_token(
                    user=account,
                    purpose=ActionToken.PURPOSE_PASSWORD_RESET,
                    ttl_seconds=app.config["PASSWORD_RESET_TOKEN_TTL"],
                )
                db.session.commit()

                reset_url = url_for("reset_password_with_token", token=raw_token, _external=True)
                mailer.send(
                    recipient=account.email,
                    subject="Reset your password",
                    body=(
                        f"Hello {account.username},\n\n"
                        "We received a request to reset your password. Open the link below to choose a new password:\n\n"
                        f"{reset_url}\n\n"
                        f"This link expires in {app.config['PASSWORD_RESET_TOKEN_TTL'] // 60} minutes. "
                        "If you did not request a password reset, you can safely ignore this email."
                    ),
                )

            # Always return the same response to prevent user enumeration
            flash(
                "If an account with that email exists, a password reset link has been sent.",
                "info",
            )
            return redirect(url_for("login"))

        return render_template("forgot_password.html")

    @app.route("/reset-password/<token>", methods=["GET", "POST"])
    def reset_password_with_token(token: str):
        record = ActionToken.get_valid(token, ActionToken.PURPOSE_PASSWORD_RESET)
        if record is None:
            flash("This password reset link is invalid or has expired.", "error")
            return redirect(url_for("forgot_password"))

        if request.method == "POST":
            new_password = request.form.get("new_password") or ""
            confirm_password = request.form.get("confirm_password") or ""

            valid_pw, err = validate_password(new_password)
            if not valid_pw:
                flash(err, "error")
                return render_template("reset_password_token.html", token=token), 400

            if new_password != confirm_password:
                flash("Passwords do not match.", "error")
                return render_template("reset_password_token.html", token=token), 400

            account = record.user
            account.set_password(new_password)
            account.rotate_session_token()
            record.mark_used()
            db.session.commit()

            if current_user.is_authenticated and current_user.id == account.id:
                logout_user()

            mailer.send(
                recipient=account.email,
                subject="Your password has been reset",
                body=(
                    f"Hello {account.username},\n\n"
                    "Your password was successfully reset and all active sessions have been signed out."
                ),
            )

            flash("Your password has been reset. You can now log in with your new password.", "success")
            return redirect(url_for("login"))

        return render_template("reset_password_token.html", token=token)

    return app


app = create_app()


if __name__ == "__main__":
    app.run()
