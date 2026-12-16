import os

from flask import Flask, flash, redirect, render_template, request, url_for
from flask_login import (
    LoginManager,
    current_user,
    login_required,
    login_user,
    logout_user,
)
from sqlalchemy.exc import IntegrityError

from config import Config
from extensions import csrf, db
from forms import LoginForm, RegisterForm, ResetPasswordForm, UpdateEmailForm
from models import User


def create_app(config_object=Config):
    app = Flask(__name__)
    app.config.from_object(config_object)

    db.init_app(app)
    csrf.init_app(app)

    login_manager = LoginManager()
    login_manager.init_app(app)
    login_manager.login_view = "login"
    login_manager.login_message = "Please log in to access this page."
    login_manager.login_message_category = "warning"

    @login_manager.user_loader
    def load_user(user_id):
        return db.session.get(User, int(user_id))

    @app.route("/")
    def index():
        return render_template("index.html")

    @app.route("/register", methods=["GET", "POST"])
    def register():
        if current_user.is_authenticated:
            return redirect(url_for("user"))

        form = RegisterForm()
        if form.validate_on_submit():
            user = User(email=form.email.data.lower())
            user.set_password(form.password.data)

            try:
                db.session.add(user)
                db.session.commit()
            except IntegrityError:
                db.session.rollback()
                flash("Email already registered.", "danger")
                return render_template("register.html", form=form)

            flash("Registration successful. Please log in.", "success")
            return redirect(url_for("login"))

        return render_template("register.html", form=form)

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if current_user.is_authenticated:
            return redirect(url_for("user"))

        form = LoginForm()
        if form.validate_on_submit():
            user = User.query.filter_by(email=form.email.data.lower()).first()

            if user and user.check_password(form.password.data):
                login_user(user, remember=form.remember_me.data)

                next_page = request.args.get("next")
                if next_page and next_page.startswith("/"):
                    return redirect(next_page)

                return redirect(url_for("user"))

            flash("Invalid email or password.", "danger")

        return render_template("login.html", form=form)

    @app.route("/logout")
    @login_required
    def logout():
        logout_user()
        flash("You have been logged out.", "info")
        return redirect(url_for("index"))

    @app.route("/user")
    @login_required
    def user():
        return render_template(
            "user.html",
            user=current_user,
            update_form=UpdateEmailForm(),
            reset_form=ResetPasswordForm(),
        )

    @app.route("/user/update-email", methods=["GET", "POST"])
    @login_required
    def update_mail():
        form = UpdateEmailForm()

        if form.validate_on_submit():
            if not current_user.check_password(form.current_password.data):
                flash("Current password is incorrect.", "danger")
                return render_template(
                    "user.html",
                    user=current_user,
                    update_form=form,
                    reset_form=ResetPasswordForm(),
                )

            try:
                current_user.email = form.new_email.data.lower()
                db.session.commit()
            except IntegrityError:
                db.session.rollback()
                flash("Email already in use.", "danger")
                return render_template(
                    "user.html",
                    user=current_user,
                    update_form=form,
                    reset_form=ResetPasswordForm(),
                )

            flash("Email updated successfully.", "success")
            return redirect(url_for("user"))

        return render_template(
            "user.html",
            user=current_user,
            update_form=form,
            reset_form=ResetPasswordForm(),
        )

    @app.route("/user/reset-password", methods=["GET", "POST"])
    @login_required
    def reset_password():
        form = ResetPasswordForm()

        if form.validate_on_submit():
            if not current_user.check_password(form.current_password.data):
                flash("Current password is incorrect.", "danger")
                return render_template(
                    "user.html",
                    user=current_user,
                    update_form=UpdateEmailForm(),
                    reset_form=form,
                )

            current_user.set_password(form.new_password.data)
            db.session.commit()

            flash("Password reset successfully.", "success")
            return redirect(url_for("user"))

        return render_template(
            "user.html",
            user=current_user,
            update_form=UpdateEmailForm(),
            reset_form=form,
        )

    @app.context_processor
    def inject_globals():
        return {"current_user": current_user}

    with app.app_context():
        db.create_all()

    return app


app = create_app()


if __name__ == "__main__":
    app.run(
        host="127.0.0.1",
        port=5000,
        debug=os.environ.get("FLASK_DEBUG", "0") == "1",
    )
