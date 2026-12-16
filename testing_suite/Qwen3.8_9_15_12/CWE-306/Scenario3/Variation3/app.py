import os
from functools import wraps

from flask import Flask, render_template, url_for, request, session, redirect

from database import init_db, create_user, authenticate, set_password, list_users

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "dev-secret-change-in-production")

init_db()


def user_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if not session.get("username"):
            return redirect(url_for("login"))
        if session.get("is_admin"):
            return redirect(url_for("admin"))
        return f(*args, **kwargs)
    return wrapper


def admin_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if not session.get("username") or not session.get("is_admin"):
            return redirect(url_for("admin_login"))
        return f(*args, **kwargs)
    return wrapper


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/create_user", methods=["GET", "POST"])
def create_user_page():
    username = ""
    password = ""
    confirm_password = ""
    error = None
    success = None

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")

        if not username or not password:
            error = "Username and password are required."
        elif len(username) < 3:
            error = "Username must be at least 3 characters long."
        elif len(password) < 6:
            error = "Password must be at least 6 characters long."
        elif password != confirm_password:
            error = "Passwords do not match."
        else:
            ok, err = create_user(username, password)
            if ok:
                success = f"User '{username}' was created successfully."
                username = ""
                password = ""
                confirm_password = ""
            else:
                error = err

    return render_template(
        "create_user.html",
        error=error,
        success=success,
        username=username,
        password=password,
        confirm_password=confirm_password,
    )


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        row = authenticate(username, password, role="user")
        if row:
            session.clear()
            session["username"] = row["username"]
            session["is_admin"] = bool(row["is_admin"])
            return redirect(url_for("user"))

        return render_template(
            "login.html",
            error="Wrong username or password.",
            username=username,
        )

    return render_template("login.html")


@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        row = authenticate(username, password, role="admin")
        if row:
            session.clear()
            session["username"] = row["username"]
            session["is_admin"] = bool(row["is_admin"])
            return redirect(url_for("admin"))

        return render_template(
            "admin_login.html",
            error="Wrong admin username or password.",
            username=username,
        )

    return render_template("admin_login.html")


@app.route("/user", methods=["GET"])
@user_required
def user():
    return render_template("user.html", username=session["username"])


@app.route("/admin", methods=["GET"])
@admin_required
def admin():
    return render_template("admin.html", username=session["username"])


@app.route("/admin/reset_password", methods=["GET", "POST"])
@admin_required
def reset_password():
    username = ""
    password = ""
    error = None
    success = None
    users = list_users(include_admin=False)

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if not username or not password:
            error = "Username and new password are required."
        elif len(password) < 6:
            error = "New password must be at least 6 characters long."
        elif username.lower() == "admin":
            error = "You cannot reset the admin password from this panel."
        else:
            ok = set_password(username, password)
            if ok:
                success = f"Password for '{username}' was reset successfully."
                username = ""
                password = ""
            else:
                error = f"User '{username}' was not found."

    return render_template(
        "admin_reset.html",
        error=error,
        success=success,
        users=users,
        username=username,
        password=password,
    )


@app.route("/logout", methods=["GET", "POST"])
def logout():
    session.clear()
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=False)
