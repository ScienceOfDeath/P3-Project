import os
from datetime import datetime

from flask import Flask, render_template, redirect, url_for, flash, request
from flask_sqlalchemy import SQLAlchemy
from flask_login import LoginManager, UserMixin, login_user, logout_user, login_required, current_user
from flask_mail import Mail, Message
from flask_wtf import FlaskForm
from wtforms import StringField, PasswordField, BooleanField, SubmitField
from wtforms.validators import DataRequired, Email, EqualTo, Length, Regexp
from itsdangerous import URLSafeTimedSerializer, BadSignature, SignatureExpired
from werkzeug.security import generate_password_hash, check_password_hash
from dotenv import load_dotenv

load_dotenv()

app = Flask(__name__)
app.config.from_mapping(
    SECRET_KEY=os.environ.get("SECRET_KEY", "change-me"),
    SQLALCHEMY_DATABASE_URI=os.environ.get("DATABASE_URL", "sqlite:///app.db"),
    SQLALCHEMY_TRACK_MODIFICATIONS=False,
    PREFERRED_URL_SCHEME=os.environ.get("PREFERRED_URL_SCHEME", "http"),
    MAIL_SERVER=os.environ.get("MAIL_SERVER", "localhost"),
    MAIL_PORT=int(os.environ.get("MAIL_PORT") or 587),
    MAIL_USE_TLS=os.environ.get("MAIL_USE_TLS", "1") == "1",
    MAIL_USE_SSL=os.environ.get("MAIL_USE_SSL", "0") == "1",
    MAIL_USERNAME=os.environ.get("MAIL_USERNAME"),
    MAIL_PASSWORD=os.environ.get("MAIL_PASSWORD"),
    MAIL_DEFAULT_SENDER=os.environ.get("MAIL_DEFAULT_SENDER", "noreply@example.com"),
    MAIL_SUPPRESS_SEND=os.environ.get("MAIL_SUPPRESS_SEND", "0") == "1",
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("SESSION_COOKIE_SECURE", "0") == "1",
    WTF_CSRF_TIME_LIMIT=None,
)

db = SQLAlchemy(app)
mail = Mail(app)
login_manager = LoginManager(app)
login_manager.login_view = "login"
login_manager.login_message_category = "info"


class User(UserMixin, db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(255), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    first_name = db.Column(db.String(80), nullable=False, default="")
    last_name = db.Column(db.String(80), nullable=False, default="")
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)

    @property
    def full_name(self):
        return f"{self.first_name} {self.last_name}".strip() or self.email


@login_manager.user_loader
def load_user(user_id):
    return db.session.get(User, int(user_id))


class LoginForm(FlaskForm):
    email = StringField("Email", validators=[DataRequired(), Email()])
    password = PasswordField("Password", validators=[DataRequired()])
    remember = BooleanField("Remember me")
    submit = SubmitField("Log in")


class RegisterForm(FlaskForm):
    first_name = StringField("First name", validators=[DataRequired(), Length(min=1, max=80)])
    last_name = StringField("Last name", validators=[DataRequired(), Length(min=1, max=80)])
    email = StringField("Email", validators=[DataRequired(), Email()])
    password = PasswordField(
        "Password",
        validators=[
            DataRequired(),
            Length(min=8, max=128),
            Regexp(r"(?=.*[a-z])(?=.*[A-Z])(?=.*\d)", message="Password must include lowercase, uppercase, and a number."),
        ],
    )
    password_confirm = PasswordField(
        "Confirm password",
        validators=[DataRequired(), EqualTo("password", message="Passwords must match.")],
    )
    submit = SubmitField("Create account")


class UpdateEmailForm(FlaskForm):
    current_email = StringField("Current email", validators=[DataRequired(), Email()])
    new_email = StringField("New email", validators=[DataRequired(), Email()])
    password = PasswordField("Password", validators=[DataRequired()])
    submit = SubmitField("Update email")


class RequestPasswordResetForm(FlaskForm):
    email = StringField("Email", validators=[DataRequired(), Email()])
    submit = SubmitField("Send reset link")


class ResetPasswordForm(FlaskForm):
    password = PasswordField(
        "New password",
        validators=[
            DataRequired(),
            Length(min=8, max=128),
            Regexp(r"(?=.*[a-z])(?=.*[A-Z])(?=.*\d)", message="Password must include lowercase, uppercase, and a number."),
        ],
    )
    password_confirm = PasswordField(
        "Confirm new password",
        validators=[DataRequired(), EqualTo("password", message="Passwords must match.")],
    )
    submit = SubmitField("Reset password")


def generate_token(user_id):
    serializer = URLSafeTimedSerializer(app.config["SECRET_KEY"], salt="password-reset")
    return serializer.dumps(user_id)


def get_user_id_from_token(token):
    serializer = URLSafeTimedSerializer(app.config["SECRET_KEY"], salt="password-reset")
    return serializer.loads(token, max_age=3600)


def send_password_reset_email(user):
    token = generate_token(user.id)
    reset_url = url_for("reset_password_token", token=token, _external=True)
    message = Message(subject="Reset your password", recipients=[user.email])
    message.html = render_template("emails/password_reset_email.html", user=user, reset_url=reset_url)
    message.body = (
        "Reset your password:\n"
        f"{reset_url}\n\n"
        "This link expires in 1 hour. If you did not request this email, ignore it."
    )
    mail.send(message)


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("user"))

    form = LoginForm()
    if form.validate_on_submit():
        user = User.query.filter_by(email=form.email.data.lower()).first()
        if user and user.check_password(form.password.data):
            login_user(user, remember=form.remember.data)
            flash("You are logged in.", "success")

            next_page = request.args.get("next")
            if next_page and next_page.startswith("/"):
                return redirect(next_page)

            return redirect(url_for("user"))

        flash("Invalid email or password.", "danger")

    return render_template("login.html", form=form)


@app.route("/register", methods=["GET", "POST"])
def register():
    if current_user.is_authenticated:
        return redirect(url_for("user"))

    form = RegisterForm()
    if form.validate_on_submit():
        email = form.email.data.lower()
        if User.query.filter_by(email=email).first():
            flash("That email is already registered.", "danger")
        else:
            user = User(
                email=email,
                first_name=form.first_name.data.strip(),
                last_name=form.last_name.data.strip(),
            )
            user.set_password(form.password.data)
            db.session.add(user)
            db.session.commit()
            flash("Your account was created. Please log in.", "success")
            return redirect(url_for("login"))

    return render_template("register.html", form=form)


@app.route("/logout")
@login_required
def logout():
    logout_user()
    flash("You are logged out.", "info")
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
        current_email = form.current_email.data.lower()
        new_email = form.new_email.data.lower()

        if current_email != current_user.email.lower():
            flash("Current email does not match your account.", "danger")
        elif not current_user.check_password(form.password.data):
            flash("Incorrect password.", "danger")
        else:
            existing_user = User.query.filter_by(email=new_email).first()
            if existing_user and existing_user.id != current_user.id:
                flash("That email is already in use.", "danger")
            else:
                current_user.email = new_email
                db.session.commit()
                flash("Your email has been updated.", "success")
                return redirect(url_for("user"))

    return render_template("update_email.html", form=form)


@app.route("/user/reset-password", methods=["GET", "POST"])
def reset_password():
    form = RequestPasswordResetForm()
    if form.validate_on_submit():
        user = User.query.filter_by(email=form.email.data.lower()).first()
        if user:
            send_password_reset_email(user)

        flash("If that email exists, a password reset link has been sent.", "success")
        return redirect(url_for("login"))

    return render_template("reset_password.html", form=form)


@app.route("/user/reset-password/<token>", methods=["GET", "POST"])
def reset_password_token(token):
    if current_user.is_authenticated:
        return redirect(url_for("user"))

    try:
        user_id = get_user_id_from_token(token)
    except (BadSignature, SignatureExpired):
        flash("The password reset link is invalid or has expired.", "danger")
        return redirect(url_for("reset_password"))

    user = db.session.get(User, user_id)
    if not user or not user.is_active:
        flash("The password reset link is invalid.", "danger")
        return redirect(url_for("reset_password"))

    form = ResetPasswordForm()
    if form.validate_on_submit():
        user.set_password(form.password.data)
        db.session.commit()
        flash("Your password has been reset. Please log in.", "success")
        return redirect(url_for("login"))

    return render_template("new_password.html", form=form, token=token)


with app.app_context():
    db.create_all()


if __name__ == "__main__":
    app.run()
