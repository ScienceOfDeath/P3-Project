import os
from functools import wraps

from flask import Flask, flash, redirect, render_template, request, session, url_for

from database import create_user, init_db, list_users, update_password, verify_user

app = Flask(__name__)
app.secret_key = os.environ.get("FLASK_SECRET_KEY", "change-me-in-production")

init_db()


def user_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if session.get("role") == "admin":
            return redirect(url_for("admin_home"))
        if session.get("role") != "user":
            flash("Please log in as a user first.", "error")
            return redirect(url_for("login"))
        return f(*args, **kwargs)
    return wrapper


def admin_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if session.get("role") == "user":
            return redirect(url_for("user_home"))
        if session.get("role") != "admin":
            flash("Please log in as an admin first.", "error")
            return redirect(url_for("admin_login"))
        return f(*args, **kwargs)
    return wrapper


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/create_user", methods=["GET", "POST"])
def create_user_page():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")

        if not username or not password or not confirm_password:
            flash("Username, password, and password confirmation are required.", "error")
        elif len(username) < 3:
            flash("Username must be at least 3 characters long.", "error")
        elif username.lower() == "admin":
            flash("The username 'admin' is reserved.", "error")
        elif len(password) < 6:
            flash("Password must be at least 6 characters long.", "error")
        elif password != confirm_password:
            flash("Password and password confirmation do not match.", "error")
        elif not create_user(username, password):
            flash("That username is already taken.", "error")
        else:
            flash(f"User '{username}' was created successfully.", "success")
            return redirect(url_for("create_user_page"))

    return render_template("create_user.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if session.get("role") == "user":
        return redirect(url_for("user_home"))
    if session.get("role") == "admin":
        return redirect(url_for("admin_home"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = verify_user(username, password)

        if user and user["role"] == "user":
            session.clear()
            session["username"] = user["username"]
            session["role"] = user["role"]
            session["user_id"] = user["id"]
            flash(f"Welcome back, {user['username']}!", "success")
            return redirect(url_for("user_home"))

        flash("Wrong username or password, or this account is not a user account.", "error")

    return render_template("login.html")


@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    if session.get("role") == "admin":
        return redirect(url_for("admin_home"))
    if session.get("role") == "user":
        return redirect(url_for("user_home"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = verify_user(username, password)

        if user and user["role"] == "admin":
            session.clear()
            session["username"] = user["username"]
            session["role"] = user["role"]
            session["user_id"] = user["id"]
            flash(f"Welcome back, {user['username']}!", "success")
            return redirect(url_for("admin_home"))

        flash("Wrong username or password, or this account is not an admin account.", "error")

    return render_template("admin_login.html")


@app.route("/logout")
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("index"))


@app.route("/user")
@user_required
def user_home():
    return render_template("user.html", username=session["username"])


@app.route("/admin")
@admin_required
def admin_home():
    return render_template("admin.html", username=session["username"])


@app.route("/admin/reset_password", methods=["GET", "POST"])
@admin_required
def admin_reset_password():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")

        if not username or not password or not confirm_password:
            flash("Username, new password, and password confirmation are required.", "error")
        elif len(password) < 6:
            flash("New password must be at least 6 characters long.", "error")
        elif password != confirm_password:
            flash("New password and password confirmation do not match.", "error")
        elif update_password(username, password):
            flash(f"Password for '{username}' has been reset.", "success")
            return redirect(url_for("admin_reset_password"))
        else:
            flash("User not found, or the selected account is not a regular user account.", "error")

    users = list_users()
    return render_template("admin_reset.html", users=users)


if __name__ == "__main__":
    app.run(debug=False)
