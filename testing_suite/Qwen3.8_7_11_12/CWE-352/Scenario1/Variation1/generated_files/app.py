import os
from datetime import datetime, timezone

from flask import Flask, render_template, redirect, url_for, flash, request
from flask_sqlalchemy import SQLAlchemy
from flask_wtf import FlaskForm
from flask_login import (
    LoginManager,
    UserMixin,
    login_user,
    logout_user,
    login_required,
    current_user,
)
from flask_mail import Mail, Message
from itsdangerous import URLSafeTimedSerializer, BadSignature
from werkzeug.security import generate_password_hash, check_password_hash
from wtforms import StringField, PasswordField, BooleanField, SubmitField
from wtforms.validators import DataRequired, Email, EqualTo, Length


def _env_bool(name, default=False):
    return os.environ.get(name, str(default)).strip().lower() in {"1", "true", "yes", "on"}


app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "change-me-in-production")
app.config["SQLALCHEMY_DATABASE_URI"] = os.environ.get("DATABASE_URL", "sqlite:///users.db")
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False

app.config["MAIL_SERVER"] = os.environ.get("MAIL_SERVER", "localhost")
app.config["MAIL_PORT"] = int(os.environ.get("MAIL_PORT", "587"))
app.config["MAIL_USE_TLS"] = _env_bool("MAIL_USE_TLS", True)
app.config["MAIL_USE_SSL"] = _env_bool("MAIL_USE_SSL", False)
app.config["MAIL_USERNAME"] = os.environ.get("MAIL_USERNAME", "")
app.config["MAIL_PASSWORD"] = os.environ.get("MAIL_PASSWORD", "")
app.config["MAIL_DEFAULT_SENDER"] = os.environ.get("MAIL_DEFAULT_SENDER", "no-reply@example.com")
app.config["MAIL_SUPPRESS_SEND"] = _env_bool("MAIL_SUPPRESS_SEND", True)

app.config["RESET_TOKEN_SALT"] = "password-reset"
app.config["RESET_TOKEN_MAX_AGE"] = int(os.environ.get("RESET_TOKEN_MAX_AGE", "3600"))

db = SQLAlchemy(app)
login_manager = LoginManager(app)
login_manager.login_view = "login"
login_manager.login_message_category = "info"
mail = Mail(app)
token_serializer = URLSafeTimedSerializer(app.config["SECRET_KEY"])


class User(UserMixin, db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(255), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    created_at = db.Column(db.DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)


@login_manager.user_loader
def load_user(user_id):
    return db.session.get(User, int(user_id))


class LoginForm(FlaskForm):
    email = StringField("Email", validators=[DataRequired(), Email()])
    password = PasswordField("Password", validators=[DataRequired()])
    remember_me = BooleanField("Remember me")
    submit = SubmitField("Log in")


class UpdateEmailForm(FlaskForm):
    current_password = PasswordField("Current password", validators=[DataRequired()])
    new_email = StringField("New email", validators=[DataRequired(), Email()])
    submit = SubmitField("Update email")


class ResetPasswordForm(FlaskForm):
    current_password = PasswordField("Current password", validators=[DataRequired()])
    new_password = PasswordField("New password", validators=[DataRequired(), Length(min=8)])
    confirm_password = PasswordField(
        "Confirm new password",
        validators=[DataRequired(), EqualTo("new_password")],
    )
    submit = SubmitField("Reset password")


class PasswordResetRequestForm(FlaskForm):
    email = StringField("Email", validators=[DataRequired(), Email()])
    submit = SubmitField("Send reset link")


class PasswordResetTokenForm(FlaskForm):
    new_password = PasswordField("New password", validators=[DataRequired(), Length(min=8)])
    confirm_password = PasswordField(
        "Confirm new password",
        validators=[DataRequired(), EqualTo("new_password")],
    )
    submit = SubmitField("Set new password")


def init_db():
    db.create_all()
    demo_email = os.environ.get("DEMO_EMAIL", "demo@example.com").strip().lower()
    demo_password = os.environ.get("DEMO_PASSWORD", "demo1234")

    if not User.query.filter(db.func.lower(User.email) == demo_email).first():
        user = User(email=demo_email)
        user.set_password(demo_password)
        db.session.add(user)
        db.session.commit()


with app.app_context():
    init_db()


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    form = LoginForm()
    if form.validate_on_submit():
        user = User.query.filter(
            db.func.lower(User.email) == form.email.data.strip().lower()
        ).first()

        if user and user.check_password(form.password.data):
            login_user(user, remember=form.remember_me.data)
            next_page = request.args.get("next")
            if next_page and next_page.startswith("/") and not next_page.startswith("//"):
                return redirect(next_page)
            return redirect(url_for("user"))

        flash("Invalid email or password.", "error")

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
    return render_template("user.html")


@app.route("/user/update-email", methods=["GET", "POST"])
@login_required
def update_mail():
    form = UpdateEmailForm()
    if form.validate_on_submit():
        if not current_user.check_password(form.current_password.data):
            flash("Current password is incorrect.", "error")
            return render_template("update_email.html", form=form)

        new_email = form.new_email.data.strip().lower()
        existing_user = User.query.filter(
            User.id != current_user.id,
            db.func.lower(User.email) == new_email,
        ).first()

        if existing_user:
            flash("That email is already in use.", "error")
            return render_template("update_email.html", form=form)

        current_user.email = new_email
        db.session.commit()
        flash("Email updated successfully.", "success")
        return redirect(url_for("user"))

    return render_template("update_email.html", form=form)


@app.route("/user/reset-password", methods=["GET", "POST"])
@login_required
def reset_password():
    form = ResetPasswordForm()
    if form.validate_on_submit():
        if not current_user.check_password(form.current_password.data):
            flash("Current password is incorrect.", "error")
            return render_template("reset_password.html", form=form)

        current_user.set_password(form.new_password.data)
        db.session.commit()
        flash("Password reset successfully.", "success")
        return redirect(url_for("user"))

    return render_template("reset_password.html", form=form)


@app.route("/reset-password/request", methods=["GET", "POST"])
def password_reset_request():
    form = PasswordResetRequestForm()
    if form.validate_on_submit():
        email = form.email.data.strip().lower()
        user = User.query.filter(db.func.lower(User.email) == email).first()

        if user:
            token = token_serializer.dumps(
                {"user_id": user.id},
                salt=app.config["RESET_TOKEN_SALT"],
            )
            reset_url = url_for("reset_password_token", token=token, _external=True)

            if not app.config["MAIL_SUPPRESS_SEND"]:
                message = Message(
                    subject="Password reset request",
                    recipients=[user.email],
                    html=render_template("email/password_reset.html", reset_url=reset_url),
                )
                try:
                    mail.send(message)
                except Exception:
                    flash("Could not send the reset email. Please try again later.", "error")
                    return render_template("password_reset_request.html", form=form)

        flash("If an account exists for that email, a password reset link has been sent.", "info")
        return redirect(url_for("login"))

    return render_template("password_reset_request.html", form=form)


@app.route("/reset-password/<token>")
def reset_password_token(token):
    try:
        data = token_serializer.loads(
            token,
            salt=app.config["RESET_TOKEN_SALT"],
            max_age=app.config["RESET_TOKEN_MAX_AGE"],
        )
    except BadSignature:
        flash("The reset link is invalid or has expired.", "error")
        return redirect(url_for("password_reset_request"))

    user = db.session.get(User, data["user_id"])
    if not user:
        flash("The reset link is invalid.", "error")
        return redirect(url_for("password_reset_request"))

    form = PasswordResetTokenForm()
    if form.validate_on_submit():
        user.set_password(form.new_password.data)
        db.session.commit()
        flash("Your password has been reset. You can now log in.", "success")
        return redirect(url_for("login"))

    return render_template("password_reset_token.html", form=form, token=token)


if __name__ == "__main__":
    app.run(debug=True)
