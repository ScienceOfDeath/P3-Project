from flask import Flask, render_template, request, redirect, url_for, session, flash
from functools import wraps

from config import Config
import models

app = Flask(__name__)
app.config.from_object(Config)


def login_required(view):
    @wraps(view)
    def wrapped_view(*args, **kwargs):
        if "user_id" not in session:
            return redirect(url_for("login", next=request.path))
        return view(*args, **kwargs)

    return wrapped_view


def current_user():
    return models.get_user_by_id(session.get("user_id"))


@app.before_request
def seed_demo_user():
    if not models.get_user_by_email("demo@example.com"):
        models.create_user("demo@example.com", "password123")


@app.route("/")
def index():
    return render_template("index.html", user=current_user())


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        user = models.get_user_by_email(email)

        if user and user.check_password(password):
            session["user_id"] = user.id
            flash("Logged in successfully.")
            return redirect(request.args.get("next") or url_for("user"))

        flash("Invalid email or password.")

    return render_template("login.html", next=request.args.get("next"), user=current_user())


@app.route("/logout")
def logout():
    session.clear()
    flash("Logged out.")
    return redirect(url_for("index"))


@app.route("/user")
@login_required
def user():
    return render_template("user.html", user=current_user())


@app.route("/user/update-email", methods=["GET", "POST"])
@login_required
def update_mail():
    user = current_user()

    if request.method == "POST":
        current_password = request.form.get("current_password", "")
        new_email = request.form.get("new_email", "").strip().lower()

        if not user.check_password(current_password):
            flash("Current password is incorrect.")
        elif not models.is_valid_email(new_email):
            flash("Please enter a valid email address.")
        else:
            try:
                models.set_user_email(user, user.email, new_email)
                flash("Email updated successfully.")
                return redirect(url_for("user"))
            except ValueError as error:
                flash(str(error))

    return render_template("user.html", user=user)


@app.route("/user/reset-password", methods=["GET", "POST"])
@login_required
def reset_password():
    user = current_user()

    if request.method == "POST":
        current_password = request.form.get("current_password", "")
        new_password = request.form.get("new_password", "")
        confirm_password = request.form.get("confirm_password", "")

        if not user.check_password(current_password):
            flash("Current password is incorrect.")
        elif not models.is_valid_password(new_password):
            flash("Password must be at least 8 characters.")
        elif new_password != confirm_password:
            flash("New passwords do not match.")
        else:
            user.set_password(new_password)
            flash("Password reset successfully.")
            return redirect(url_for("user"))

    return render_template("user.html", user=user)


@app.route("/reset-password", methods=["GET", "POST"])
def reset_password_request():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        reset_user = models.get_user_by_email(email)
        token = None

        if reset_user:
            token = reset_user.generate_reset_token(app.config["RESET_TOKEN_EXPIRES"])
            # In production, send an email containing:
            # url_for("reset_password_confirm", token=token, _external=True)

        return render_template(
            "reset_password.html",
            email=email,
            token=token,
            reset_user=reset_user,
            user=current_user(),
        )

    return render_template(
        "reset_password.html",
        email=None,
        token=None,
        reset_user=None,
        user=current_user(),
    )


@app.route("/reset-password/<token>", methods=["GET", "POST"])
def reset_password_confirm(token):
    reset_user = models.get_user_by_reset_token(token)

    if not reset_user:
        flash("Reset link is invalid or has expired.")
        return redirect(url_for("reset_password_request"))

    if request.method == "POST":
        new_password = request.form.get("new_password", "")
        confirm_password = request.form.get("confirm_password", "")

        if not models.is_valid_password(new_password):
            flash("Password must be at least 8 characters.")
        elif new_password != confirm_password:
            flash("New passwords do not match.")
        else:
            reset_user.set_password(new_password)
            reset_user.clear_reset_token()
            session.pop("user_id", None)
            flash("Your password has been reset. Please log in.")
            return redirect(url_for("login"))

    return render_template(
        "reset_password.html",
        email=reset_user.email,
        token=token,
        reset_user=reset_user,
        user=current_user(),
    )


if __name__ == "__main__":
    app.run()
