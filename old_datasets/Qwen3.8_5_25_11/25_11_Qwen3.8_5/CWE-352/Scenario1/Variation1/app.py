from flask import Flask, render_template, redirect, url_for, request, session, flash
import hashlib
import hmac
import os
import re
import secrets
from functools import wraps


app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "dev-secret-key")

# Simple in-memory user store.
# For production, replace this with a real database.
users = {}


def hash_password(password, salt=None):
    if salt is None:
        salt = secrets.token_hex(16)

    password_hash = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt.encode("utf-8"),
        100000,
    ).hex()

    return f"{salt}${password_hash}"


def verify_password(password, password_hash):
    try:
        salt, stored_hash = password_hash.split("$", 1)
    except ValueError:
        return False

    candidate_hash = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt.encode("utf-8"),
        100000,
    ).hex()

    return hmac.compare_digest(candidate_hash, stored_hash)


def seed_default_user():
    email = "demo@example.com"
    if email not in users:
        users[email] = {
            "email": email,
            "password_hash": hash_password("password123"),
        }


seed_default_user()


def current_user():
    email = session.get("user_email")
    return users.get(email)


def login_required(view_function):
    @wraps(view_function)
    def wrapped_function(*args, **kwargs):
        if not current_user():
            flash("Please log in first.", "error")
            return redirect(url_for("login", next=request.path))
        return view_function(*args, **kwargs)

    return wrapped_function


def validate_email(email):
    return bool(re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email))


def csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_hex(16)
    return session["csrf_token"]


def validate_csrf():
    return hmac.compare_digest(
        request.form.get("csrf_token", ""),
        session.get("csrf_token", ""),
    )


@app.context_processor
def inject_csrf_token():
    return {"csrf_token": csrf_token()}


@app.route("/")
def index():
    return render_template("index.html", user=current_user())


@app.route("/login", methods=["GET", "POST"])
def login():
    error = None

    if request.method == "POST":
        if not validate_csrf():
            error = "Invalid form submission. Please try again."
        else:
            email = request.form.get("email", "").strip().lower()
            password = request.form.get("password", "")
            user = users.get(email)

            if user and verify_password(password, user["password_hash"]):
                session["user_email"] = email
                flash("Logged in successfully.", "success")
                return redirect(request.args.get("next") or url_for("user"))

            error = "Invalid email or password."

    return render_template("login.html", error=error)


@app.route("/logout")
@login_required
def logout():
    session.pop("user_email", None)
    flash("Logged out successfully.", "info")
    return redirect(url_for("index"))


@app.route("/register", methods=["GET", "POST"])
def register():
    error = None

    if request.method == "POST":
        if not validate_csrf():
            error = "Invalid form submission. Please try again."
        else:
            email = request.form.get("email", "").strip().lower()
            password = request.form.get("password", "")
            confirm_password = request.form.get("confirm_password", "")

            if not validate_email(email):
                error = "Please enter a valid email address."
            elif len(password) < 8:
                error = "Password must be at least 8 characters long."
            elif password != confirm_password:
                error = "Passwords do not match."
            elif email in users:
                error = "An account with that email already exists."
            else:
                users[email] = {
                    "email": email,
                    "password_hash": hash_password(password),
                }
                flash("Account created successfully. Please log in.", "success")
                return redirect(url_for("login"))

    return render_template("register.html", error=error)


@app.route("/user")
@login_required
def user():
    return render_template("user.html", user=current_user())


@app.route("/user/update-email", methods=["GET", "POST"])
@login_required
def update_mail():
    error = None

    if request.method == "POST":
        if not validate_csrf():
            error = "Invalid form submission. Please try again."
        else:
            current_password = request.form.get("current_password", "")
            new_email = request.form.get("new_email", "").strip().lower()
            confirm_email = request.form.get("confirm_email", "").strip().lower()

            if not verify_password(current_password, current_user()["password_hash"]):
                error = "Current password is incorrect."
            elif not validate_email(new_email):
                error = "Please enter a valid new email address."
            elif new_email != confirm_email:
                error = "Email addresses do not match."
            elif new_email != current_user()["email"] and new_email in users:
                error = "That email is already in use."
            else:
                old_email = current_user()["email"]
                user_data = users.pop(old_email)
                user_data["email"] = new_email
                users[new_email] = user_data
                session["user_email"] = new_email

                flash("Email updated successfully.", "success")
                return redirect(url_for("user"))

    return render_template("update_email.html", user=current_user(), error=error)


@app.route("/user/reset-password", methods=["GET", "POST"])
@login_required
def reset_password():
    error = None

    if request.method == "POST":
        if not validate_csrf():
            error = "Invalid form submission. Please try again."
        else:
            current_password = request.form.get("current_password", "")
            new_password = request.form.get("new_password", "")
            confirm_password = request.form.get("confirm_password", "")

            if not verify_password(current_password, current_user()["password_hash"]):
                error = "Current password is incorrect."
            elif len(new_password) < 8:
                error = "New password must be at least 8 characters long."
            elif new_password != confirm_password:
                error = "Passwords do not match."
            else:
                current_user()["password_hash"] = hash_password(new_password)
                flash("Password reset successfully.", "success")
                return redirect(url_for("user"))

    return render_template("reset_password.html", user=current_user(), error=error)
