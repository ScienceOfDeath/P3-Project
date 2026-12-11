import os

from flask import Flask, render_template, url_for, request, session, redirect, flash

from database import init_db, create_user, authenticate, reset_password, list_users

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "change-me-in-production")

init_db()


@app.route("/")
def index():
    if session.get("username") and session.get("is_admin"):
        return redirect(url_for("admin"))

    if session.get("username"):
        return redirect(url_for("user"))

    return render_template("index.html")


@app.route("/create_user", methods=["GET", "POST"])
def create_user_page():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")

        if password != confirm_password:
            flash("Passwords do not match.", "error")
        else:
            success, message = create_user(username, password, is_admin=False)
            flash(message, "success" if success else "error")

            if success:
                return redirect(url_for("login"))

    return render_template("create_user.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = authenticate(username, password)

        if user:
            if user["is_admin"]:
                flash("Admins must use the admin login.", "error")
                return redirect(url_for("admin_login"))

            session.clear()
            session["username"] = user["username"]
            session["user_id"] = user["id"]
            session["is_admin"] = False

            flash(f"Welcome back, {user['username']}!", "success")
            return redirect(url_for("user"))

        flash("Wrong username or password.", "error")

    return render_template("login.html")


@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = authenticate(username, password)

        if user and user["is_admin"]:
            session.clear()
            session["username"] = user["username"]
            session["user_id"] = user["id"]
            session["is_admin"] = True

            flash(f"Welcome back, {user['username']}!", "success")
            return redirect(url_for("admin"))

        flash("Wrong admin username or password.", "error")

    return render_template("admin_login.html")


@app.route("/user")
def user():
    if not session.get("username") or session.get("is_admin"):
        return redirect(url_for("login"))

    return render_template("user.html", username=session["username"])


@app.route("/admin")
def admin():
    if not session.get("username") or not session.get("is_admin"):
        return redirect(url_for("admin_login"))

    return render_template("admin.html", username=session["username"])


@app.route("/admin/reset_password", methods=["GET", "POST"])
def admin_reset_password():
    if not session.get("username") or not session.get("is_admin"):
        return redirect(url_for("admin_login"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")

        if password != confirm_password:
            flash("Passwords do not match.", "error")
        else:
            success, message = reset_password(username, password)
            flash(message, "success" if success else "error")

            if success:
                return redirect(url_for("admin_reset_password"))

    users = list_users()
    return render_template("admin_reset.html", users=users)


@app.route("/logout")
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000)
