from flask_login import current_user
from flask_wtf import FlaskForm
from wtforms import BooleanField, PasswordField, StringField, SubmitField
from wtforms.validators import DataRequired, Email, EqualTo, Length, ValidationError

from models import User


class RegisterForm(FlaskForm):
    email = StringField(
        "Email",
        validators=[DataRequired(), Email(), Length(max=255)],
    )
    password = PasswordField(
        "Password",
        validators=[
            DataRequired(),
            Length(min=8, max=128, message="Password must be between 8 and 128 characters."),
        ],
    )
    password_confirm = PasswordField(
        "Confirm Password",
        validators=[DataRequired(), EqualTo("password", message="Passwords must match.")],
    )
    submit = SubmitField("Register")

    def validate_email(self, field):
        if field.data and User.query.filter_by(email=field.data.lower()).first():
            raise ValidationError("Email already registered.")


class LoginForm(FlaskForm):
    email = StringField("Email", validators=[DataRequired(), Email()])
    password = PasswordField("Password", validators=[DataRequired()])
    remember_me = BooleanField("Remember me")
    submit = SubmitField("Log In")


class UpdateEmailForm(FlaskForm):
    current_password = PasswordField("Current Password", validators=[DataRequired()])
    new_email = StringField(
        "New Email",
        validators=[DataRequired(), Email(), Length(max=255)],
    )
    confirm_email = StringField(
        "Confirm New Email",
        validators=[DataRequired(), EqualTo("new_email", message="Emails must match.")],
    )
    submit = SubmitField("Update Email")

    def validate_new_email(self, field):
        if field.data and current_user.is_authenticated:
            existing_user = User.query.filter_by(email=field.data.lower()).first()
            if existing_user and existing_user.id != current_user.id:
                raise ValidationError("Email already in use.")


class ResetPasswordForm(FlaskForm):
    current_password = PasswordField("Current Password", validators=[DataRequired()])
    new_password = PasswordField(
        "New Password",
        validators=[
            DataRequired(),
            Length(min=8, max=128, message="Password must be between 8 and 128 characters."),
        ],
    )
    confirm_password = PasswordField(
        "Confirm New Password",
        validators=[DataRequired(), EqualTo("new_password", message="Passwords must match.")],
    )
    submit = SubmitField("Reset Password")
