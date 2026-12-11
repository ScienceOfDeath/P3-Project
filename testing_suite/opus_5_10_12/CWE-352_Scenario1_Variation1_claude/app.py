import os
import re
import secrets
from datetime import datetime, timezone
from functools import wraps

from flask import (
    Flask,
    abort,
    flash,
    g,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy.exc import IntegrityError
from werkzeug.security import check_password_hash, generate_password_hash

db = SQLAlchemy()

# --------------------------------------------------------------------------- #
# Validation rules
# --------------------------------------------------------------------------- #
EMAIL_MAX_LENGTH = 254
PASSWORD_MIN_LENGTH = 8
PASSWORD_MAX_LENGTH = 128
# Pragmatic check: one "@", no whitespace, a dot in the domain part.
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def normalize_email(email):
    return (email or "").strip().lower()


def validate_email(email):
    """Return an error message, or None if the (normalized) email is valid."""
    if not email:
        return "E-mail is required."
    if len(email) > EMAIL_MAX_LENGTH:
        return f"E-mail must be at most {EMAIL_MAX_LENGTH} characters."
    if not EMAIL_RE.match(email):
        return "Please enter a valid e-mail address."
    return None


def validate_password(password):
    """Return an error message, or None if the password meets the policy."""
    if len(password) < PASSWORD_MIN_LENGTH:
        return f"Password must be at least {PASSWORD_MIN_LENGTH} characters."
    if len(password) > PASSWORD_MAX_LENGTH:
        return f"Password must be at most {PASSWORD_MAX_LENGTH} characters."
    return None


# --------------------------------------------------------------------------- #
# Model
# --------------------------------------------------------------------------- #
class User(db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(EMAIL_MAX_LENGTH), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    # Bumped whenever credentials change; sessions carrying an older value are
    # rejected, which logs the user out everywhere else.
    session_version = db.Column(db.Integer, nullable=False, default=0)
    created_at = db.Column(db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))
    updated_at = db.Column(
        db.DateTime,
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)


# --------------------------------------------------------------------------- #
# Session / auth helpers
# --------------------------------------------------------------------------- #
def login_user(user):
    # Clearing the session first prevents session fixation.
    session.clear()
    session["user_id"] = user.id
    session["session_version"] = user.session_version
    session.permanent = True


def logout_user():
    session.clear()


def load_logged_in_user():
    g.user = None
    user_id = session.get("user_id")
    if user_id is None:
        return
    user = db.session.get(User, user_id)
    if user is None or session.get("session_version") != user.session_version:
        session.clear()
        return
    g.user = user


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.user is None:
            flash("Please log in to continue.", "error")
            return redirect(url_for("login", next=request.path))
        return view(*args, **kwargs)

    return wrapped


def is_safe_redirect(target):
    # Only allow relative, same-site paths (no "//evil.com" or "http://...").
    return bool(target) and target.startswith("/") and not target.startswith("//") and "\\" not in target


# --------------------------------------------------------------------------- #
# CSRF protection
# --------------------------------------------------------------------------- #
def get_csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


def verify_csrf():
    if request.method != "POST":
        return
    expected = session.get("csrf_token")
    submitted = request.form.get("csrf_token", "")
    if not expected or not secrets.compare_digest(expected, submitted):
        abort(400, description="Invalid or missing CSRF token.")


# --------------------------------------------------------------------------- #
# App factory
# --------------------------------------------------------------------------- #
def create_app(test_config=None):
    app = Flask(__name__, instance_relative_config=True)

    secret_key = os.environ.get("SECRET_KEY")
    if not secret_key:
        # Fine for local development; set SECRET_KEY in production so sessions
        # survive restarts and are shared across workers.
        secret_key = secrets.token_hex(32)

    app.config.from_mapping(
        SECRET_KEY=secret_key,
        SQLALCHEMY_DATABASE_URI=os.environ.get(
            "DATABASE_URL", "sqlite:///" + os.path.join(app.instance_path, "app.db")
        ),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("SESSION_COOKIE_SECURE", "0") == "1",
    )
    if test_config:
        app.config.update(test_config)

    os.makedirs(app.instance_path, exist_ok=True)
    db.init_app(app)
    with app.app_context():
        db.create_all()

    app.before_request(load_logged_in_user)
    app.before_request(verify_csrf)
    app.jinja_env.globals["csrf_token"] = get_csrf_token

    register_routes(app)
    return app


# --------------------------------------------------------------------------- #
# Routes
# --------------------------------------------------------------------------- #
def register_routes(app):
    @app.route("/")
    def index():
        return render_template("index.html")

    @app.route("/register", methods=["GET", "POST"])
    def register():
        if g.user:
            return redirect(url_for("user"))
        if request.method == "POST":
            email = normalize_email(request.form.get("email"))
            password = request.form.get("password", "")
            confirm = request.form.get("confirm_password", "")

            error = validate_email(email) or validate_password(password)
            if not error and password != confirm:
                error = "Passwords do not match."
            if not error:
                new_user = User(email=email)
                new_user.set_password(password)
                db.session.add(new_user)
                try:
                    db.session.commit()
                except IntegrityError:
                    db.session.rollback()
                    error = "An account with that e-mail already exists."
            if error:
                flash(error, "error")
                return render_template("register.html", email=email), 400

            login_user(new_user)
            flash("Account created.", "success")
            return redirect(url_for("user"))
        return render_template("register.html")

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if g.user:
            return redirect(url_for("user"))
        if request.method == "POST":
            email = normalize_email(request.form.get("email"))
            password = request.form.get("password", "")
            found = User.query.filter_by(email=email).first()
            if found is None or not found.check_password(password):
                # Same message for both cases to avoid revealing which e-mails exist.
                flash("Invalid e-mail or password.", "error")
                return render_template("login.html", email=email), 401

            login_user(found)
            next_url = request.args.get("next")
            return redirect(next_url if is_safe_redirect(next_url) else url_for("user"))
        return render_template("login.html")

    @app.route("/logout", methods=["POST"])
    def logout():
        logout_user()
        flash("You have been logged out.", "success")
        return redirect(url_for("index"))

    @app.route("/user")
    @login_required
    def user():
        return render_template("user.html", user=g.user)

    @app.route("/user/update-email", methods=["POST"])
    @login_required
    def update_mail():
        current_user = g.user
        new_email = normalize_email(request.form.get("new_email"))
        password = request.form.get("current_password", "")

        if not current_user.check_password(password):
            flash("Current password is incorrect.", "error")
            return redirect(url_for("user"))

        error = validate_email(new_email)
        if not error and new_email == current_user.email:
            error = "That is already your e-mail address."
        if error:
            flash(error, "error")
            return redirect(url_for("user"))

        current_user.email = new_email
        try:
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            flash("That e-mail address is already in use.", "error")
            return redirect(url_for("user"))

        flash("Your e-mail address has been updated.", "success")
        return redirect(url_for("user"))

    @app.route("/user/reset-password", methods=["POST"])
    @login_required
    def reset_password():
        current_user = g.user
        current_password = request.form.get("current_password", "")
        new_password = request.form.get("new_password", "")
        confirm = request.form.get("confirm_password", "")

        if not current_user.check_password(current_password):
            flash("Current password is incorrect.", "error")
            return redirect(url_for("user"))

        error = validate_password(new_password)
        if not error and new_password != confirm:
            error = "New passwords do not match."
        if not error and current_user.check_password(new_password):
            error = "New password must be different from the current password."
        if error:
            flash(error, "error")
            return redirect(url_for("user"))

        current_user.set_password(new_password)
        # Invalidate all other sessions, then re-issue this one.
        current_user.session_version += 1
        db.session.commit()
        login_user(current_user)

        flash("Your password has been changed.", "success")
        return redirect(url_for("user"))


app = create_app()

if __name__ == "__main__":
    app.run()
