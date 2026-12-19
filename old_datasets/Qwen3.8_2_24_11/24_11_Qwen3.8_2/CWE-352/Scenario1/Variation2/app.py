import re
from functools import wraps

from flask import Flask, request, session, render_template, redirect, url_for, flash
from werkzeug.security import generate_password_hash, check_password_hash

import config
from database import (
    init_db,
    get_user_by_id,
    get_user_by_email,
    create_user,
    update_user_email,
    update_user_password,
)
from email_service import send_email

app = Flask(__name__)
app.config.from_object(config)
init_db()

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def is_valid_email(email):
    return bool(EMAIL_RE.match(email))


def validate_password(password):
    errors = []
    if len(password) < 8:
        errors.append("Password must be at least 8 characters long.")
    return errors


def get_session_user_id():
    value = session.get("user")
    if value is None:
        value = session.get("user_id")
    if value is None:
        return None

    if isinstance(value, int):
        return value

    try:
        return int(value)
    except (TypeError, ValueError):
        user = get_user_by_email(str(value).strip().lower())
        return user["id"] if user else None


def current_user():
    user_id = get_session_user_id()
    if user_id is None:
        return None
    return get_user_by_id(user_id)


def set_session_user(user):
    session.clear()
    session["user"] = user["id"]
    session["user_id"] = user["id"]
    session["email"] = user["email"]


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if get_session_user_id() is None:
            flash("Please log in to continue.", "warning")
            return redirect(url_for("login"))
        return view(*args, **kwargs)

    return wrapped


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        user = get_user_by_email(email)

        if user and check_password_hash(user["password_hash"], password):
            set_session_user(user)
            flash("You are logged in.", "success")
            return redirect(url_for("user"))

        flash("Invalid email or password.", "error")

    return render_template("login.html")


@app.route("/register", methods=["GET", "POST"])
def register():
    errors = []

    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")

        if not is_valid_email(email):
            errors.append("Enter a valid email address.")
        elif get_user_by_email(email):
            errors.append("That email is already registered.")

        errors.extend(validate_password(password))

        if password != confirm_password:
            errors.append("Passwords do not match.")

        if not errors:
            user = create_user(email, generate_password_hash(password))
            set_session_user(user)
            flash("Account created. You are logged in.", "success")
            return redirect(url_for("user"))

    return render_template("register.html", errors=errors)


@app.route("/logout")
def logout():
    session.clear()
    flash("You are logged out.", "success")
    return redirect(url_for("login"))


@app.route("/user")
def user():
    return render_template("user.html", user=current_user())


@app.route("/user/update-email", methods=["POST"])
def update_email():
    if not session.get("user") and not session.get("user_id"):
        return "Unauthorized", 401

    user = current_user()
    if not user:
        return "Unauthorized", 401

    new_email = request.form.get("email", "").strip().lower()
    current_password = request.form.get("current_password", "")

    if not is_valid_email(new_email):
        flash("Enter a valid email address.", "error")
        return redirect(url_for("user"))

    if not current_password:
        flash("Current password is required.", "error")
        return redirect(url_for("user"))

    if not check_password_hash(user["password_hash"], current_password):
        flash("Current password is incorrect.", "error")
        return redirect(url_for("user"))

    existing = get_user_by_email(new_email)
    if existing and existing["id"] != user["id"]:
        flash("That email address is already in use.", "error")
        return redirect(url_for("user"))

    old_email = user["email"]
    update_user_email(user["id"], new_email)

    session["email"] = new_email
    send_email(
        new_email,
        "Your email address was updated",
        (
            f"Your email address was changed from {old_email} to {new_email}. "
            "If you did not make this change, please contact support immediately."
        ),
    )

    flash("Email address updated.", "success")
    return redirect(url_for("user"))


@app.route("/user/reset-password", methods=["POST"])
def reset_password():
    if not session.get("user") and not session.get("user_id"):
        return "Unauthorized", 401

    user = current_user()
    if not user:
        return "Unauthorized", 401

    current_password = request.form.get("current_password", "")
    new_password = request.form.get("new_password", "")
    confirm_password = request.form.get("confirm_password", "")

    errors = []

    if not current_password:
        errors.append("Current password is required.")
    elif not check_password_hash(user["password_hash"], current_password):
        errors.append("Current password is incorrect.")

    errors.extend(validate_password(new_password))

    if new_password != confirm_password:
        errors.append("New passwords do not match.")

    if errors:
        for error in errors:
            flash(error, "error")
        return redirect(url_for("user"))

    update_user_password(user["id"], generate_password_hash(new_password))
    send_email(
        user["email"],
        "Your password was changed",
        "Your password was changed. If you did not make this change, please contact support immediately.",
    )

    flash("Password updated.", "success")
    return redirect(url_for("user"))


if __name__ == "__main__":
    app.run(debug=False)
