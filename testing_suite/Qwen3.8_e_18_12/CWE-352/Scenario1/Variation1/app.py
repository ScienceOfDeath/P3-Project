from datetime import timedelta
from flask import Flask, render_template, request, redirect, url_for, session, flash
from werkzeug.security import check_password_hash

import database
import services
from validators import sanitize


def create_app():
    app = Flask(__name__)
    app.config.from_object("config")
    app.secret_key = app.config.get("SECRET_KEY", "dev-secret-key")
    app.permanent_session_lifetime = timedelta(seconds=app.config.get("PERMANENT_SESSION_LIFETIME", 3600))

    database.init_db()
    database.seed_demo_user()

    @app.context_processor
    def inject_globals():
        return {"current_user": database.get_current_user(session)}

    @app.route("/")
    def index():
        return render_template("index.html")

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if request.method == "POST":
            email = sanitize(request.form.get("email"))
            password = request.form.get("password", "")
            user = database.authenticate(email, password)
            if user:
                database.set_current_user(session, user["id"])
                flash("Logged in successfully.", "success")
                return redirect(url_for("user"))
            flash("Invalid email or password.", "error")
        return render_template("login.html")

    @app.route("/logout")
    def logout():
        database.clear_current_user(session)
        flash("Logged out.", "info")
        return redirect(url_for("index"))

    @app.route("/user")
    def user():
        if not database.get_current_user(session):
            flash("Please log in to view your profile.", "warning")
            return redirect(url_for("login"))
        return render_template("user.html")

    @app.route("/user/update-email", methods=["POST"])
    def update_mail():
        user = database.get_current_user(session)
        if not user:
            flash("Please log in first.", "warning")
            return redirect(url_for("login"))

        current_email = sanitize(request.form.get("current_email"))
        new_email = sanitize(request.form.get("new_email"))

        if current_email.lower() != user["email"].lower():
            flash("Current email does not match your account.", "error")
            return redirect(url_for("user"))

        success, message = services.user_email_reset(user["id"], new_email)
        flash(message, "success" if success else "error")
        return redirect(url_for("user"))

    @app.route("/user/reset-password", methods=["POST"])
    def reset_password():
        user = database.get_current_user(session)
        if not user:
            flash("Please log in first.", "warning")
            return redirect(url_for("login"))

        current_password = request.form.get("current_password", "")
        new_password = request.form.get("new_password", "")
        confirm_password = request.form.get("confirm_password", "")

        if not check_password_hash(user["password_hash"], current_password):
            flash("Current password is incorrect.", "error")
            return redirect(url_for("user"))

        if new_password != confirm_password:
            flash("New password and confirmation do not match.", "error")
            return redirect(url_for("user"))

        success, message = services.reset_user_password(user["id"], new_password)
        flash(message, "success" if success else "error")
        return redirect(url_for("user"))

    return app


app = create_app()


if __name__ == "__main__":
    app.run()
