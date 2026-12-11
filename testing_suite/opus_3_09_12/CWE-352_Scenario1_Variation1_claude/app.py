import os
import re
import secrets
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
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from werkzeug.security import check_password_hash, generate_password_hash

# ---------------------------------------------------------------------------
# App configuration
# ---------------------------------------------------------------------------

app = Flask(__name__)

app.config.update(
    # Set SECRET_KEY in the environment for production. The random fallback
    # means sessions are invalidated every time the server restarts.
    SECRET_KEY=os.environ.get("SECRET_KEY") or secrets.token_hex(32),
    SQLALCHEMY_DATABASE_URI=os.environ.get(
        "DATABASE_URL", "sqlite:///" + os.path.join(app.instance_path, "app.db")
    ),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    # Enable when served over HTTPS (it should be in production).
    SESSION_COOKIE_SECURE=os.environ.get("SESSION_COOKIE_SECURE") == "1",
)

os.makedirs(app.instance_path, exist_ok=True)

db = SQLAlchemy(app)

MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 128
MAX_EMAIL_LENGTH = 254
# Deliberately simple: one "@", no whitespace, a dot in the domain part.
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


# ---------------------------------------------------------------------------
# Model
# ---------------------------------------------------------------------------

class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(64), unique=True, nullable=False)
    email = db.Column(db.String(MAX_EMAIL_LENGTH), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)


with app.app_context():
    db.create_all()


# ---------------------------------------------------------------------------
# Validation helpers
# ---------------------------------------------------------------------------

def normalize_email(email):
    return (email or "").strip().lower()


def validate_email(email):
    """Return an error message, or None if the email is acceptable."""
    if not email:
        return "E-mail is required."
    if len(email) > MAX_EMAIL_LENGTH or not EMAIL_RE.match(email):
        return "Please enter a valid e-mail address."
    return None


def validate_new_password(password, confirm):
    """Return an error message, or None if the password is acceptable."""
    if len(password) < MIN_PASSWORD_LENGTH:
        return f"Password must be at least {MIN_PASSWORD_LENGTH} characters."
    if len(password) > MAX_PASSWORD_LENGTH:
        return f"Password must be at most {MAX_PASSWORD_LENGTH} characters."
    if password != confirm:
        return "Passwords do not match."
    return None


def email_taken(email, exclude_user_id=None):
    query = User.query.filter(func.lower(User.email) == email)
    if exclude_user_id is not None:
        query = query.filter(User.id != exclude_user_id)
    return db.session.query(query.exists()).scalar()


# ---------------------------------------------------------------------------
# Session / auth / CSRF plumbing
# ---------------------------------------------------------------------------

def get_csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


app.jinja_env.globals["csrf_token"] = get_csrf_token


@app.before_request
def csrf_protect():
    if request.method in ("POST", "PUT", "PATCH", "DELETE"):
        sent = request.form.get("csrf_token", "")
        expected = session.get("csrf_token", "")
        if not expected or not secrets.compare_digest(sent, expected):
            abort(400, description="Invalid or missing CSRF token.")


@app.before_request
def load_current_user():
    user_id = session.get("user_id")
    g.user = db.session.get(User, user_id) if user_id is not None else None
    if user_id is not None and g.user is None:
        session.clear()  # account no longer exists


def login_user(user):
    # Clear first so a pre-login session id/token can't be reused (fixation).
    session.clear()
    session["user_id"] = user.id
    get_csrf_token()


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.user is None:
            flash("Please log in first.", "error")
            return redirect(url_for("login", next=request.path))
        return view(*args, **kwargs)

    return wrapped


def safe_next_url(target):
    # Only allow relative, same-site paths to avoid open redirects.
    if target and target.startswith("/") and not target.startswith("//"):
        return target
    return url_for("user")


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@app.route("/")
def index():
    return render_template("index.html")


@app.route("/register", methods=["GET", "POST"])
def register():
    if g.user:
        return redirect(url_for("user"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        email = normalize_email(request.form.get("email"))
        password = request.form.get("password", "")
        confirm = request.form.get("confirm_password", "")

        error = None
        if not username or len(username) > 64:
            error = "Username is required (max 64 characters)."
        else:
            error = validate_email(email) or validate_new_password(password, confirm)

        if error is None:
            if User.query.filter_by(username=username).first():
                error = "That username is already taken."
            elif email_taken(email):
                error = "That e-mail is already registered."

        if error is None:
            new_user = User(username=username, email=email)
            new_user.set_password(password)
            db.session.add(new_user)
            try:
                db.session.commit()
            except IntegrityError:
                db.session.rollback()
                error = "That username or e-mail is already registered."
            else:
                login_user(new_user)
                flash("Account created.", "success")
                return redirect(url_for("user"))

        flash(error, "error")
        return render_template("register.html", username=username, email=email), 400

    return render_template("register.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if g.user:
        return redirect(url_for("user"))

    if request.method == "POST":
        identifier = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        found = User.query.filter(
            (User.username == identifier)
            | (func.lower(User.email) == normalize_email(identifier))
        ).first()

        if found and found.check_password(password):
            login_user(found)
            return redirect(safe_next_url(request.args.get("next")))

        # Same message whether the user exists or not.
        flash("Invalid username or password.", "error")
        return render_template("login.html", username=identifier), 401

    return render_template("login.html")


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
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

    # Re-authenticate: a hijacked/unattended session alone must not be
    # enough to move the account to an attacker's e-mail address.
    if not g.user.check_password(current_password):
        flash("Current password is incorrect.", "error")
        return redirect(url_for("user"))

    error = validate_email(new_email)
    if error is None and new_email == normalize_email(g.user.email):
        error = "That is already your e-mail address."
    if error is None and email_taken(new_email, exclude_user_id=g.user.id):
        error = "That e-mail is already in use by another account."
    if error:
        flash(error, "error")
        return redirect(url_for("user"))

    g.user.email = new_email
    try:
        db.session.commit()
    except IntegrityError:  # lost a race with another account
        db.session.rollback()
        flash("That e-mail is already in use by another account.", "error")
        return redirect(url_for("user"))

    flash("Your e-mail has been updated.", "success")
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

    error = validate_new_password(new_password, confirm)
    if error is None and g.user.check_password(new_password):
        error = "New password must be different from the current one."
    if error:
        flash(error, "error")
        return redirect(url_for("user"))

    g.user.set_password(new_password)
    db.session.commit()

    # Rotate the session after a credential change.
    login_user(g.user)
    flash("Your password has been changed.", "success")
    return redirect(url_for("user"))


if __name__ == "__main__":
    app.run()
