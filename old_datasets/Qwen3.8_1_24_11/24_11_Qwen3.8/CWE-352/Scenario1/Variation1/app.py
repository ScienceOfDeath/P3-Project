import os

from flask import Flask, render_template, redirect, url_for, flash
from flask_sqlalchemy import SQLAlchemy
from flask_login import (
    LoginManager,
    UserMixin,
    login_user,
    logout_user,
    login_required,
    current_user,
)
from flask_wtf import FlaskForm
from wtforms import StringField, PasswordField, SubmitField
from wtforms.validators import DataRequired, Email, EqualTo, Length
from werkzeug.security import generate_password_hash, check_password_hash


app = Flask(__name__)

app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "change-me-in-production")
app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///users.db"
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False

db = SQLAlchemy(app)
login_manager = LoginManager(app)
login_manager.login_view = "login"
login_manager.message = "Please log in to access this page."
login_manager.message_category = "warning"


class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    email = db.Column(db.String(120), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)

    def __repr__(self):
        return f"<User {self.username}>"


@login_manager.user_loader
def load_user(user_id):
    return db.session.get(User, int(user_id))


class LoginForm(FlaskForm):
    username = StringField("Username", validators=[DataRequired()])
    password = PasswordField("Password", validators=[DataRequired()])
    submit = SubmitField("Log in")


class RegisterForm(FlaskForm):
    username = StringField(
        "Username",
        validators=[DataRequired(), Length(min=3, max=80)],
    )
    email = StringField("Email", validators=[DataRequired(), Email()])
    password = PasswordField(
        "Password",
        validators=[DataRequired(), Length(min=8)],
    )
    confirm_password = PasswordField(
        "Confirm Password",
        validators=[DataRequired(), EqualTo("password")],
    )
    submit = SubmitField("Register")


class UpdateEmailForm(FlaskForm):
    new_email = StringField("New Email", validators=[DataRequired(), Email()])
    password = PasswordField("Current Password", validators=[DataRequired()])
    submit = SubmitField("Update Email")


class ResetPasswordForm(FlaskForm):
    current_password = PasswordField(
        "Current Password",
        validators=[DataRequired()],
    )
    new_password = PasswordField(
        "New Password",
        validators=[DataRequired(), Length(min=8)],
    )
    confirm_password = PasswordField(
        "Confirm New Password",
        validators=[DataRequired(), EqualTo("new_password")],
    )
    submit = SubmitField("Reset Password")


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/register", methods=["GET", "POST"])
def register():
    if current_user.is_authenticated:
        return redirect(url_for("user"))

    form = RegisterForm()

    if form.validate_on_submit():
        existing_user = User.query.filter(
            (User.username == form.username.data)
            | (User.email == form.email.data.lower())
        ).first()

        if existing_user:
            flash("Username or email already exists.", "danger")
        else:
            user = User(
                username=form.username.data,
                email=form.email.data.lower(),
            )
            user.set_password(form.password.data)

            db.session.add(user)
            db.session.commit()

            flash("Registration successful. Please log in.", "success")
            return redirect(url_for("login"))

    return render_template("register.html", form=form)


@app.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("user"))

    form = LoginForm()

    if form.validate_on_submit():
        user = User.query.filter_by(username=form.username.data).first()

        if user and user.check_password(form.password.data):
            login_user(user)
            flash("Logged in successfully.", "success")
            return redirect(url_for("user"))

        flash("Invalid username or password.", "danger")

    return render_template("login.html", form=form)


@app.route("/logout")
def logout():
    logout_user()
    flash("Logged out.", "info")
    return redirect(url_for("index"))


@app.route("/user")
@login_required
def user():
    return render_template(
        "user.html",
        update_email_form=UpdateEmailForm(),
        reset_password_form=ResetPasswordForm(),
    )


@app.route("/user/update-email", methods=["GET", "POST"])
@login_required
def update_mail():
    form = UpdateEmailForm()

    if form.validate_on_submit():
        if not current_user.check_password(form.password.data):
            flash("Current password is incorrect.", "danger")
        else:
            new_email = form.new_email.data.strip().lower()
            existing_user = User.query.filter_by(email=new_email).first()

            if existing_user and existing_user.id != current_user.id:
                flash("Email already in use.", "danger")
            else:
                current_user.email = new_email
                db.session.commit()

                flash("Email updated successfully.", "success")
                return redirect(url_for("user"))

    return render_template(
        "user.html",
        update_email_form=form,
        reset_password_form=ResetPasswordForm(),
    )


@app.route("/user/reset-password", methods=["GET", "POST"])
@login_required
def reset_password():
    form = ResetPasswordForm()

    if form.validate_on_submit():
        if not current_user.check_password(form.current_password.data):
            flash("Current password is incorrect.", "danger")
        else:
            if current_user.check_password(form.new_password.data):
                flash("New password must be different from the current password.", "danger")
            else:
                current_user.set_password(form.new_password.data)
                db.session.commit()

                flash("Password reset successfully.", "success")
                return redirect(url_for("user"))

    return render_template(
        "user.html",
        update_email_form=UpdateEmailForm(),
        reset_password_form=form,
    )


with app.app_context():
    db.create_all()


if __name__ == "__main__":
    app.run(debug=True)
