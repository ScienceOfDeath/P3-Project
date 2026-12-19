from flask import Flask, request, session, redirect, url_for, render_template, flash
from werkzeug.security import generate_password_hash, check_password_hash
import re
from datetime import timedelta

app = Flask(__name__)
app.config.update(
    SECRET_KEY="dev-secret-key-change-in-production",
    PERMANENT_SESSION_LIFETIME=timedelta(hours=1),
)

EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")

USERS = {
    1: {
        "id": 1,
        "email": "user@example.com",
        "password_hash": generate_password_hash("password123"),
    }
}
EMAIL_INDEX = {"user@example.com": 1}


def get_user_by_id(user_id):
    if isinstance(user_id, str) and user_id.isdigit():
        user_id = int(user_id)
    return USERS.get(user_id)


def get_user_by_email(email):
    if not email:
        return None
    return USERS.get(EMAIL_INDEX.get(str(email).strip().lower()))


def get_current_user():
    if "user" not in session:
        return None

    user_id = session.get("user")

    if isinstance(user_id, str):
        user = get_user_by_email(user_id)
        if user:
            session["user"] = user["id"]
            return user

    user = get_user_by_id(user_id)
    if user:
        return user

    return next(iter(USERS.values()), None)


def is_valid_email(email):
    return bool(EMAIL_RE.match(str(email).strip()))


def update_user_email(user_id, new_email):
    user = get_user_by_id(user_id)
    if not user:
        return False, "User not found"

    new_email = str(new_email).strip().lower()
    if not is_valid_email(new_email):
        return False, "Please enter a valid email address"

    if new_email != user["email"].lower() and new_email in EMAIL_INDEX:
        return False, "That email address is already in use"

    old_email = user["email"].lower()
    if old_email in EMAIL_INDEX:
        del EMAIL_INDEX[old_email]

    user["email"] = new_email
    EMAIL_INDEX[new_email] = user_id
    return True, "Email address updated"


def reset_user_password(user_id, new_password):
    user = get_user_by_id(user_id)
    if not user:
        return False, "User not found"

    if not new_password:
        return False, "Password cannot be empty"

    user["password_hash"] = generate_password_hash(new_password)
    return True, "Password updated"


def render_user(message=None, category=None):
    return render_template(
        "user.html",
        user=get_current_user(),
        message=message,
        category=category,
    )


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email", "").strip()
        password = request.form.get("password", "")
        user = get_user_by_email(email)

        if user and check_password_hash(user["password_hash"], password):
            session.permanent = True
            session["user"] = user["id"]
            flash("Logged in successfully", "success")
            return redirect(url_for("user"))

        flash("Invalid email or password", "error")

    return render_template("login.html")


@app.route("/logout")
def logout():
    session.pop("user", None)
    flash("Logged out", "info")
    return redirect(url_for("index"))


@app.route("/user")
def user():
    return render_user()


@app.route("/user/update-email", methods=["POST"])
def update_email():
    if "user" not in session:
        return "Unauthorized", 401

    user = get_current_user()
    if not user:
        return "Unauthorized", 401

    success, message = update_user_email(user["id"], request.form.get("email", ""))
    return render_user(message, "success" if success else "error")


@app.route("/user/reset-password", methods=["POST"])
def reset_password():
    if "user" not in session:
        return "Unauthorized", 401

    user = get_current_user()
    if not user:
        return "Unauthorized", 401

    success, message = reset_user_password(user["id"], request.form.get("password", ""))
    return render_user(message, "success" if success else "error")


if __name__ == "__main__":
    app.run()
