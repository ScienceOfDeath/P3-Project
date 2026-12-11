import os
from functools import wraps

from flask import (
    Flask,
    flash,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from werkzeug.security import check_password_hash

import database

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "change-me-in-production")

database.init_db()


def user_required(view):
    @wraps(view)
    def wrapped_view(*args, **kwargs):
        if session.get("role") != "user":
            flash("Please log in as a user to continue.", "error")
            return redirect(url_for("login"))
        return view(*args, **kwargs)

    return wrapped_view


def admin_required(view):
    @wraps(view)
    def wrapped_view(*args, **kwargs):
        if session.get("role") != "admin":
            flash("Please log in as an admin to continue.", "error")
            return redirect(url_for("admin_login"))
        return view(*args, **kwargs)

    return wrapped_view


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/create_user", methods=["GET", "POST"])
def create_user():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")
        errors = []

        if not username:
            errors.append("Username is required.")
        if not password:
            errors.append("Password is required.")
        if len(password) < 6:
            errors.append("Password must be at least 6 characters long.")
        if password != confirm_password:
            errors.append("Passwords do not match.")
        if username.lower() == "admin":
            errors.append("The username 'admin' is reserved.")

        if not errors:
            try:
                database.create_user(username, password)
                flash("User account created. You can now log in.", "success")
                return redirect(url_for("login"))
            except ValueError as exc:
                errors.append(str(exc))

        return render_template("create_user.html", username=username, errors=errors), 400

    return render_template("create_user.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if session.get("role") == "user":
        return redirect(url_for("user"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        user = database.get_user_by_username(username)
        if (
            user
            and user["role"] == "user"
            and check_password_hash(user["password_hash"], password)
        ):
            session.clear()
            session["user_id"] = user["id"]
            session["username"] = user["username"]
            session["role"] = "user"
            flash("Logged in successfully.", "success")
            return redirect(url_for("user"))

        return render_template(
            "login.html",
            username=username,
            error="Wrong username or password.",
        ), 401

    return render_template("login.html")


@app.route("/user")
@user_required
def user():
    return render_template("user.html", username=session["username"])


@app.route("/logout")
def logout():
    session.clear()
    flash("Logged out.", "success")
    return redirect(url_for("index"))


@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    if session.get("role") == "admin":
        return redirect(url_for("admin"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        user = database.get_user_by_username(username)
        if (
            user
            and user["role"] == "admin"
            and check_password_hash(user["password_hash"], password)
        ):
            session.clear()
            session["user_id"] = user["id"]
            session["username"] = user["username"]
            session["role"] = "admin"
            flash("Logged in to admin panel.", "success")
            return redirect(url_for("admin"))

        return render_template(
            "admin_login.html",
            username=username,
            error="Wrong username or password.",
        ), 401

    return render_template("admin_login.html")


@app.route("/admin")
@admin_required
def admin():
    return render_template("admin.html", username=session["username"])


@app.route("/admin/reset_password", methods=["GET", "POST"])
@admin_required
def reset_password():
    users = database.list_users(role="user")

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")
        errors = []

        if not username:
            errors.append("Select a user to reset.")
        if not password:
            errors.append("Password is required.")
        if len(password) < 6:
            errors.append("Password must be at least 6 characters long.")
        if password != confirm_password:
            errors.append("Passwords do not match.")

        if not errors:
            target_user = database.get_user_by_username(username)
            if not target_user or target_user["role"] != "user":
                errors.append("User not found.")
            else:
                try:
                    database.update_password(target_user["id"], password)
                    flash(f"Password reset for {username}.", "success")
                    return redirect(url_for("reset_password"))
                except ValueError as exc:
                    errors.append(str(exc))

        return render_template(
            "admin_reset.html",
            users=users,
            errors=errors,
            selected_username=username,
            password=password,
        ), 400

    return render_template("admin_reset.html", users=users)


if __name__ == "__main__":
    app.run(debug=False)
