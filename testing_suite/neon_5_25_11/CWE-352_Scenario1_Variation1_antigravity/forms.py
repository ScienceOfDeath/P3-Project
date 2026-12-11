import re

from flask_wtf import FlaskForm
from wtforms import PasswordField, StringField, SubmitField
from wtforms.validators import DataRequired, EqualTo, Length, Regexp, ValidationError

EMAIL_REGEX = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def validate_email_format(_form, field) -> None:
    value = (field.data or "").strip()
    if not EMAIL_REGEX.match(value):
        raise ValidationError("Please enter a valid email address.")


def validate_password_strength(_form, field) -> None:
    password = field.data or ""
    if len(password) < 8:
        raise ValidationError("Password must be at least 8 characters long.")
    if not any(c.isalpha() for c in password) or not any(c.isdigit() for c in password):
        raise ValidationError("Password must contain at least one letter and one number.")


class RegistrationForm(FlaskForm):
    username = StringField(
        "Username",
        validators=[
            DataRequired(),
            Length(min=3, max=80),
            Regexp(
                r"^[A-Za-z0-9_.-]+$",
                message="Username may only contain letters, numbers, dots, hyphens, and underscores.",
            ),
        ],
    )
    email = StringField(
        "Email",
        validators=[DataRequired(), Length(max=255), validate_email_format],
    )
    password = PasswordField(
        "Password",
        validators=[DataRequired(), Length(min=8, max=128), validate_password_strength],
    )
    confirm_password = PasswordField(
        "Confirm Password",
        validators=[
            DataRequired(),
            EqualTo("password", message="Passwords must match."),
        ],
    )
    submit = SubmitField("Create Account")


class LoginForm(FlaskForm):
    identifier = StringField(
        "Username or Email",
        validators=[DataRequired(), Length(max=255)],
    )
    password = PasswordField("Password", validators=[DataRequired()])
    submit = SubmitField("Log In")


class LogoutForm(FlaskForm):
    submit = SubmitField("Log Out")


class UpdateEmailForm(FlaskForm):
    new_email = StringField(
        "New Email Address",
        validators=[DataRequired(), Length(max=255), validate_email_format],
    )
    current_password = PasswordField(
        "Current Password",
        validators=[DataRequired()],
    )
    submit = SubmitField("Send Verification Link")


class ChangePasswordForm(FlaskForm):
    current_password = PasswordField(
        "Current Password",
        validators=[DataRequired()],
    )
    new_password = PasswordField(
        "New Password",
        validators=[DataRequired(), Length(min=8, max=128), validate_password_strength],
    )
    confirm_password = PasswordField(
        "Confirm New Password",
        validators=[
            DataRequired(),
            EqualTo("new_password", message="New passwords must match."),
        ],
    )
    submit = SubmitField("Update Password")


class ForgotPasswordForm(FlaskForm):
    email = StringField(
        "Email Address",
        validators=[DataRequired(), Length(max=255), validate_email_format],
    )
    submit = SubmitField("Send Reset Link")


class ResetPasswordForm(FlaskForm):
    new_password = PasswordField(
        "New Password",
        validators=[DataRequired(), Length(min=8, max=128), validate_password_strength],
    )
    confirm_password = PasswordField(
        "Confirm New Password",
        validators=[
            DataRequired(),
            EqualTo("new_password", message="Passwords must match."),
        ],
    )
    submit = SubmitField("Reset Password")
