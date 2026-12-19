from flask import Flask, flash, redirect, render_template, request, session, url_for
import hashlib
import os
import secrets
from datetime import datetime, timedelta, timezone

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "dev-secret-key-change-in-production")
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    PERMANENT_SESSION_LIFETIME=timedelta(hours=1),
)

USERS = {}


def hash_password(password):
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        bytes.fromhex(salt),
        120_000
    ).hex()
    return f"{salt}${digest}"


def verify_password(password, password_hash):
    try:
        salt, digest = password_hash.split("$", 1)
    except ValueError:
        return False

    candidate = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        bytes.fromhex(salt),
        120_000
    ).hex()

    return secrets.compare_digest(candidate, digest)


def normalize_email(email):
    return (email or "").strip().lower()


def is_valid_email(email):
    email = normalize_email(email)

    if not email or "@" not in email or " " in email:
        return False

    local, domain = email.rsplit("@", 1)
    return bool(local) and bool(domain)


def get_user(email):
    return USERS.get(normalize_email(email))


def get_or_create_user(email):
    email = normalize_email(email)

    if email not in USERS:
        USERS[email] = {
            "email": email,
            "password_hash": hash_password(secrets.token_urlsafe(16)),
            "created_at": datetime.now(timezone.utc).isoformat(),
        }

    return USERS[email]


def seed_default_user():
    email = "alice@example.com"
    password = "password123"

    if email not in USERS:
        USERS[email] = {
            "email": email,
            "password_hash": hash_password(password),
            "created_at": datetime.now(timezone.utc).isoformat(),
        }


seed_default_user()


def reset_user_email(email, new_email, current_password=None):
    email = normalize_email(email)
    new_email = normalize_email(new_email)

    if not is_valid_email(email):
        return False, "Invalid current e-mail address.", None

    if not is_valid_email(new_email):
        return False, "Invalid e-mail address.", None

    user = get_or_create_user(email)

    if current_password is not None and current_password != "" and not verify_password(
        current_password,
        user["password_hash"]
    ):
        return False, "Current password is incorrect.", None

    if new_email != email and new_email in USERS:
        return False, "E-mail already in use.", None

    USERS.pop(email, None)
    user["email"] = new_email
    USERS[new_email] = user

    return True, "E-mail updated successfully.", new_email


def reset_user_password(email, new_password, current_password=None, confirm_password=None):
    email = normalize_email(email)

    if not is_valid_email(email):
        return False, "Invalid e-mail address."

    if not new_password:
        return False, "New password is required."

    if confirm_password is not None and confirm_password != "" and new_password != confirm_password:
        return False, "Passwords do not match."

    user = get_or_create_user(email)

    if current_password is not None and current_password != "" and not verify_password(
        current_password,
        user["password_hash"]
    ):
        return False, "Current password is incorrect."

    user["password_hash"] = hash_password(new_password)
    return True, "Password updated successfully."


@app.route("/")
def index():
    return render_template("index.html", user=session.get("user"))


@app.route("/login", methods=["GET", "POST"])
def login():
    error = None

    if request.method == "POST":
        email = normalize_email(request.form.get("email", ""))
        password = request.form.get("password", "")
        user = get_user(email)

        if user and verify_password(password, user["password_hash"]):
            session["user"] = email
            flash("Logged in successfully.", "success")
            return redirect(url_for("user"))

        error = "Invalid email or password."

    return render_template("login.html", error=error)


@app.route("/logout")
def logout():
    session.clear()
    flash("Logged out.", "success")
    return redirect(url_for("index"))


@app.route("/user")
def user():
    if "user" not in session:
        return redirect(url_for("login"))

    current_email = normalize_email(session["user"])

    if not is_valid_email(current_email):
        session.clear()
        return redirect(url_for("login"))

    user = get_or_create_user(current_email)
    session["user"] = current_email

    return render_template("user.html", user=user)


@app.route("/user/update-email", methods=["POST"])
def update_email():
    if "user" not in session:
        return "Unauthorized", 401

    current_email = normalize_email(session["user"])

    if not is_valid_email(current_email):
        session.clear()
        return "Unauthorized", 401

    new_email = normalize_email(
        request.form.get("email") or request.form.get("new_email") or ""
    )
    current_password = request.form.get("current_password")

    success, message, updated_email = reset_user_email(
        current_email,
        new_email,
        current_password
    )

    if success:
        session["user"] = updated_email
        user = get_or_create_user(updated_email)
        return render_template(
            "user.html",
            user=user,
            message=message,
            message_category="success"
        )

    user = get_or_create_user(current_email)
    return render_template(
        "user.html",
        user=user,
        message=message,
        message_category="error"
    )


@app.route("/user/reset-password", methods=["POST"])
def reset_password():
    if "user" not in session:
        return "Unauthorized", 401

    current_email = normalize_email(session["user"])

    if not is_valid_email(current_email):
        session.clear()
        return "Unauthorized", 401

    new_password = request.form.get("password") or request.form.get("new_password") or ""
    current_password = request.form.get("current_password")
    confirm_password = request.form.get("confirm_password")

    success, message = reset_user_password(
        current_email,
        new_password,
        current_password,
        confirm_password
    )

    user = get_or_create_user(current_email)

    if success:
        return render_template(
            "user.html",
            user=user,
            message=message,
            message_category="success"
        )

    return render_template(
        "user.html",
        user=user,
        message=message,
        message_category="error"
    )
