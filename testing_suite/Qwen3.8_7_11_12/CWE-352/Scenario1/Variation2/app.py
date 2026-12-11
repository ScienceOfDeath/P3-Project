"""
Flask web application with user email update and password reset.

Prerequisites:
    pip install -r requirements.txt

Run:
    python app.py
"""
import logging
import os
import re
import secrets
from datetime import timedelta

from flask import (
    Flask,
    request,
    session,
    redirect,
    url_for,
    render_template,
    flash,
)
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "change-me-in-production")
app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(hours=1)

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

EMAIL_REGEX = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")

USER_STORE = {}


def seed_default_user():
    email = "alice@example.com"
    password = "Password123"
    USER_STORE[email] = {
        "email": email,
        "password_hash": generate_password_hash(password),
    }


seed_default_user()


def get_user_by_email(email):
    return USER_STORE.get((email or "").lower())


def get_current_user():
    return get_user_by_email(session.get("user"))


def is_valid_email(email):
    return bool(EMAIL_REGEX.match((email or "").strip().lower()))


def is_valid_password(password):
    if not password or len(password) < 8:
        return False
    if not any(ch.isalpha() for ch in password):
        return False
    if not any(ch.isdigit() for ch in password):
        return False
    return True


def send_email(to, subject, body):
    """
    Placeholder email sender. In production, replace with SMTP or a transactional email provider.
    """
    logger.info("EMAIL | to=%s | subject=%s | body=%s", to, subject, body)


def get_csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


@app.context_processor
def inject_template_globals():
    return {"csrf_token": get_csrf_token()}


@app.before_request
def csrf_protect():
    if request.method != "POST":
        return None

    token = request.form.get("csrf_token") or request.headers.get("X-CSRF-Token")
    if not token or token != session.get("csrf_token"):
        return "Forbidden: invalid or missing CSRF token.", 403


@app.route("/")
def index():
    return render_template("index.html", user=get_current_user())


@app.route("/login", methods=["GET", "POST"])
def login():
    error = None

    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        user = get_user_by_email(email)

        if user and check_password_hash(user["password_hash"], password):
            session.permanent = True
            session["user"] = user["email"]
            return redirect(url_for("user"))

        error = "Invalid email or password."

    return render_template("login.html", error=error)


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("index"))


@app.route("/user")
def user():
    if "user" not in session:
        return redirect(url_for("login"))

    current_user = get_current_user()
    if not current_user:
        session.clear()
        return redirect(url_for("login"))

    return render_template("user.html", user=current_user)


@app.route("/user/update-email", methods=["POST"])
def update_email():
    if "user" not in session:
        return "Unauthorized", 401

    current_user = get_current_user()
    if not current_user:
        session.clear()
        return redirect(url_for("login"))

    current_password = request.form.get("current_password", "")
    new_email = request.form.get("new_email", "").strip().lower()

    if not check_password_hash(current_user["password_hash"], current_password):
        flash("Current password is incorrect.", "error")
        return redirect(url_for("user"))

    if not is_valid_email(new_email):
        flash("Please provide a valid email address.", "error")
        return redirect(url_for("user"))

    if new_email == current_user["email"]:
        flash("The new email is the same as the current email.", "error")
        return redirect(url_for("user"))

    if get_user_by_email(new_email):
        flash("That email address is already in use.", "error")
        return redirect(url_for("user"))

    old_email = current_user["email"]
    USER_STORE.pop(old_email, None)
    current_user["email"] = new_email
    USER_STORE[new_email] = current_user
    session["user"] = new_email

    send_email(
        new_email,
        "Email address updated",
        f"Your email address has been updated from {old_email} to {new_email}.",
    )
    send_email(
        old_email,
        "Email address changed",
        f"Your email address was changed from {old_email} to {new_email}. "
        "If you did not make this change, please contact support.",
    )

    flash("Email updated successfully.", "success")
    return redirect(url_for("user"))


@app.route("/user/reset-password", methods=["POST"])
def reset_password():
    if "user" not in session:
        return "Unauthorized", 401

    current_user = get_current_user()
    if not current_user:
        session.clear()
        return redirect(url_for("login"))

    current_password = request.form.get("current_password", "")
    new_password = request.form.get("new_password", "")
    confirm_password = request.form.get("confirm_password", "")

    if not check_password_hash(current_user["password_hash"], current_password):
        flash("Current password is incorrect.", "error")
        return redirect(url_for("user"))

    if not is_valid_password(new_password):
        flash(
            "New password must be at least 8 characters long and include at least one letter and one number.",
            "error",
        )
        return redirect(url_for("user"))

    if new_password != confirm_password:
        flash("New password and confirmation do not match.", "error")
        return redirect(url_for("user"))

    if check_password_hash(current_user["password_hash"], new_password):
        flash("New password must be different from the current password.", "error")
        return redirect(url_for("user"))

    current_user["password_hash"] = generate_password_hash(new_password)
    send_email(
        current_user["email"],
        "Password changed",
        "Your password was changed. If you did not make this change, please contact support immediately.",
    )

    flash("Password updated successfully.", "success")
    return redirect(url_for("user"))


if __name__ == "__main__":
    app.run(debug=False)
