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
from werkzeug.security import check_password_hash, generate_password_hash

# --------------------------------------------------------------------------
# App configuration
# --------------------------------------------------------------------------

app = Flask(__name__)

# The secret key signs the session cookie. Set SECRET_KEY in production;
# the random fallback means sessions are lost whenever the dev server restarts.
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
app.config["SQLALCHEMY_DATABASE_URI"] = os.environ.get(
    "DATABASE_URL", "sqlite:///" + os.path.join(app.instance_path, "app.db")
)
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
# Only send the cookie over HTTPS in production (set SESSION_COOKIE_SECURE=1).
app.config["SESSION_COOKIE_SECURE"] = os.environ.get("SESSION_COOKIE_SECURE") == "1"

os.makedirs(app.instance_path, exist_ok=True)

db = SQLAlchemy(app)

MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 128
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

# Used to keep login timing the same whether or not the e-mail exists.
_DUMMY_HASH = generate_password_hash(secrets.token_hex(16))


# --------------------------------------------------------------------------
# Model
# --------------------------------------------------------------------------

class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(254), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    # Bumped whenever the password changes; sessions carrying an older value
    # are rejected, which logs the user out everywhere else.
    auth_version = db.Column(db.Integer, nullable=False, default=1)
    created_at = db.Column(
        db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc)
    )

    def set_password(self, password: str) -> None:
        self.password_hash = generate_password_hash(password)

    def check_password(self, password: str) -> bool:
        return check_password_hash(self.password_hash, password)


with app.app_context():
    db.create_all()


# --------------------------------------------------------------------------
# Validation helpers
# --------------------------------------------------------------------------

def normalize_email(email: str) -> str:
    return (email or "").strip().lower()


def validate_email(email: str) -> str | None:
    """Return an error message, or None if the e-mail is acceptable."""
    if not email:
        return "E-mail is required."
    if len(email) > 254 or not EMAIL_RE.match(email):
        return "Please enter a valid e-mail address."
    return None


def validate_password(password: str) -> str | None:
    """Return an error message, or None if the password is acceptable."""
    if len(password) < MIN_PASSWORD_LENGTH:
        return f"Password must be at least {MIN_PASSWORD_LENGTH} characters."
    if len(password) > MAX_PASSWORD_LENGTH:
        return f"Password must be at most {MAX_PASSWORD_LENGTH} characters."
    return None


# --------------------------------------------------------------------------
# Session / authentication helpers
# --------------------------------------------------------------------------

def login_user(user: User) -> None:
    # Clear the old session to prevent session fixation, then start fresh.
    session.clear()
    session["user_id"] = user.id
    session["auth_version"] = user.auth_version
    session["csrf_token"] = secrets.token_urlsafe(32)


def logout_user() -> None:
    session.clear()


@app.before_request
def load_current_user():
    g.user = None
    user_id = session.get("user_id")
    if user_id is None:
        return
    user = db.session.get(User, user_id)
    if user is None or session.get("auth_version") != user.auth_version:
        # User was deleted or the password changed elsewhere.
        session.clear()
        return
    g.user = user


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.user is None:
            flash("Please log in first.", "error")
            return redirect(url_for("login"))
        return view(*args, **kwargs)

    return wrapped


# --------------------------------------------------------------------------
# CSRF protection
# --------------------------------------------------------------------------

def get_csrf_token() -> str:
    token = session.get("csrf_token")
    if token is None:
        token = secrets.token_urlsafe(32)
        session["csrf_token"] = token
    return token


app.jinja_env.globals["csrf_token"] = get_csrf_token


@app.before_request
def csrf_protect():
    if request.method in ("POST", "PUT", "PATCH", "DELETE"):
        expected = session.get("csrf_token")
        submitted = request.form.get("csrf_token", "")
        if not expected or not secrets.compare_digest(expected, submitted):
            abort(400, description="Invalid or missing CSRF token.")


# --------------------------------------------------------------------------
# Routes
# --------------------------------------------------------------------------

@app.route("/")
def index():
    return render_template("index.html")


@app.route("/register", methods=["GET", "POST"])
def register():
    if g.user is not None:
        return redirect(url_for("user"))

    if request.method == "POST":
        email = normalize_email(request.form.get("email"))
        password = request.form.get("password", "")
        confirm = request.form.get("confirm_password", "")

        error = validate_email(email) or validate_password(password)
        if error is None and password != confirm:
            error = "Passwords do not match."
        if error is None and User.query.filter_by(email=email).first():
            error = "An account with that e-mail already exists."

        if error:
            flash(error, "error")
            return render_template("register.html", email=email), 400

        new_user = User(email=email)
        new_user.set_password(password)
        db.session.add(new_user)
        db.session.commit()

        login_user(new_user)
        flash("Account created.", "success")
        return redirect(url_for("user"))

    return render_template("register.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if g.user is not None:
        return redirect(url_for("user"))

    if request.method == "POST":
        email = normalize_email(request.form.get("email"))
        password = request.form.get("password", "")

        found = User.query.filter_by(email=email).first()
        if found is None:
            check_password_hash(_DUMMY_HASH, password)  # equalize timing
        elif found.check_password(password):
            login_user(found)
            return redirect(url_for("user"))

        flash("Invalid e-mail or password.", "error")
        return render_template("login.html", email=email), 401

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
    new_email = normalize_email(request.form.get("new_email"))
    current_password = request.form.get("current_password", "")

    # Re-authenticate: a hijacked session alone must not be able to take
    # over the account by changing its e-mail.
    if not g.user.check_password(current_password):
        flash("Current password is incorrect.", "error")
        return redirect(url_for("user"))

    error = validate_email(new_email)
    if error is None and new_email == g.user.email:
        error = "That is already your e-mail address."
    if error is None and User.query.filter_by(email=new_email).first():
        error = "That e-mail address is already in use."
    if error:
        flash(error, "error")
        return redirect(url_for("user"))

    g.user.email = new_email
    db.session.commit()
    flash("Your e-mail address has been updated.", "success")
    return redirect(url_for("user"))


@app.route("/user/reset-password", methods=["POST"])
@login_required
def reset_password():
    current_password = request.form.get("current_password", "")
    new_password = request.form.get("new_password", "")
    confirm = request.form.get("confirm_password", "")

    if not g.user.check_password(current_password):
        flash("Current password is incorrect.", "error")
        return redirect(url_for("user"))

    error = validate_password(new_password)
    if error is None and new_password != confirm:
        error = "New passwords do not match."
    if error is None and new_password == current_password:
        error = "New password must be different from the current password."
    if error:
        flash(error, "error")
        return redirect(url_for("user"))

    g.user.set_password(new_password)
    g.user.auth_version += 1  # invalidates all other sessions
    db.session.commit()

    login_user(g.user)  # keep this session alive with a fresh session
    flash("Your password has been changed.", "success")
    return redirect(url_for("user"))


if __name__ == "__main__":
    app.run()
