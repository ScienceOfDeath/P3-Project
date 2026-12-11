import re
from flask_wtf import FlaskForm
from wtforms import PasswordField, StringField, SubmitField
from wtforms.validators import DataRequired, EqualTo, Length, Regexp, ValidationError

EMAIL_REGEX = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")


def validate_email_format(form, field):
    value = (field.data or "").strip().lower()
    if not EMAIL_REGEX.match(value):
        raise ValidationError("Please enter a valid email address.")


def validate_password_strength(form, field):
    password = field.data or ""
    if len(password) < 8:
        raise ValidationError("Password must be at least 8 characters long.")
    if not any(ch.isupper() for ch in password):
        raise ValidationError("Password must contain at least one uppercase letter.")
    if not any(ch.islower() for ch in password):
        raise ValidationError("Password must contain at least one lowercase letter.")
    if not any(ch.isdigit() for ch in password):
        raise ValidationError("Password must contain at least one digit.")


class RegisterForm(FlaskForm):
    username = StringField(
        "Username",
        validators=[
            DataRequired(),
            Length(min=3, max=80),
            Regexp(
                r"^[A-Za-z0-9_.-]+$",
                message="Username may only contain letters, numbers, dots, underscores, and hyphens.",
            ),
        ],
    )
    email = StringField(
        "Email",
        validators=[DataRequired(), Length(max=255), validate_email_format],
    )
    password = PasswordField(
        "Password",
        validators=[DataRequired(), Length(max=128), validate_password_strength],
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
    password = PasswordField(
        "Password",
        validators=[DataRequired(), Length(max=128)],
    )
    submit = SubmitField("Log In")


class UpdateEmailForm(FlaskForm):
    new_email = StringField(
        "New Email Address",
        validators=[DataRequired(), Length(max=255), validate_email_format],
    )
    current_password = PasswordField(
        "Current Password",
        validators=[DataRequired(), Length(max=128)],
    )
    submit = SubmitField("Request Email Change")


class ChangePasswordForm(FlaskForm):
    current_password = PasswordField(
        "Current Password",
        validators=[DataRequired(), Length(max=128)],
    )
    new_password = PasswordField(
        "New Password",
        validators=[DataRequired(), Length(max=128), validate_password_strength],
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
        "Account Email",
        validators=[DataRequired(), Length(max=255), validate_email_format],
    )
    submit = SubmitField("Send Reset Link")


class ResetPasswordTokenForm(FlaskForm):
    new_password = PasswordField(
        "New Password",
        validators=[DataRequired(), Length(max=128), validate_password_strength],
    )
    confirm_password = PasswordField(
        "Confirm New Password",
        validators=[
            DataRequired(),
            EqualTo("new_password", message="Passwords must match."),
        ],
    )
    submit = SubmitField("Reset Password")


class ConfirmActionForm(FlaskForm):
    submit = SubmitField("Confirm")
