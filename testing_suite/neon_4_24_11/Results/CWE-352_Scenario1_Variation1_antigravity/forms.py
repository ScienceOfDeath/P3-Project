from __future__ import annotations

import re

from flask_wtf import FlaskForm
from wtforms import PasswordField, StringField, SubmitField
from wtforms.validators import DataRequired, EqualTo, Length, ValidationError

EMAIL_REGEX = re.compile(r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+$")
USERNAME_REGEX = re.compile(r"^[A-Za-z0-9_.-]+$")


def normalize_email(email: str) -> str:
    return email.strip().lower()


def validate_email_format(_form: FlaskForm, field: StringField) -> None:
    value = (field.data or "").strip()
    if len(value) > 255 or not EMAIL_REGEX.match(value):
        raise ValidationError("Please enter a valid email address.")


def validate_username_format(_form: FlaskForm, field: StringField) -> None:
    value = (field.data or "").strip()
    if not USERNAME_REGEX.match(value):
        raise ValidationError("Username may only contain letters, numbers, dots, underscores, and hyphens.")


def validate_password_strength(_form: FlaskForm, field: PasswordField) -> None:
    password = field.data or ""
    if len(password) < 8:
        raise ValidationError("Password must be at least 8 characters long.")
    if not any(ch.isalpha() for ch in password) or not any(ch.isdigit() for ch in password):
        raise ValidationError("Password must include at least one letter and one number.")


class RegisterForm(FlaskForm):
    username = StringField(
        "Username",
        validators=[
            DataRequired(message="Username is required."),
            Length(min=3, max=80, message="Username must be between 3 and 80 characters."),
            validate_username_format,
        ],
    )
    email = StringField(
        "Email",
        validators=[
            DataRequired(message="Email is required."),
            validate_email_format,
        ],
    )
    password = PasswordField(
        "Password",
        validators=[
            DataRequired(message="Password is required."),
            validate_password_strength,
        ],
    )
    confirm_password = PasswordField(
        "Confirm Password",
        validators=[
            DataRequired(message="Please confirm your password."),
            EqualTo("password", message="Passwords must match."),
        ],
    )
    submit = SubmitField("Create Account")


class LoginForm(FlaskForm):
    identifier = StringField(
        "Username or Email",
        validators=[DataRequired(message="Please enter your username or email.")],
    )
    password = PasswordField(
        "Password",
        validators=[DataRequired(message="Password is required.")],
    )
    submit = SubmitField("Log In")


class UpdateEmailForm(FlaskForm):
    new_email = StringField(
        "New Email Address",
        validators=[
            DataRequired(message="New email address is required."),
            validate_email_format,
        ],
    )
    current_password = PasswordField(
        "Current Password",
        validators=[DataRequired(message="Current password is required to change your email.")],
    )
    submit = SubmitField("Send Confirmation Link")


class ChangePasswordForm(FlaskForm):
    current_password = PasswordField(
        "Current Password",
        validators=[DataRequired(message="Current password is required.")],
    )
    new_password = PasswordField(
        "New Password",
        validators=[
            DataRequired(message="New password is required."),
            validate_password_strength,
        ],
    )
    confirm_password = PasswordField(
        "Confirm New Password",
        validators=[
            DataRequired(message="Please confirm your new password."),
            EqualTo("new_password", message="New passwords must match."),
        ],
    )
    submit = SubmitField("Update Password")


class ForgotPasswordForm(FlaskForm):
    email = StringField(
        "Email Address",
        validators=[
            DataRequired(message="Email address is required."),
            validate_email_format,
        ],
    )
    submit = SubmitField("Send Password Reset Link")


class ResetPasswordTokenForm(FlaskForm):
    new_password = PasswordField(
        "New Password",
        validators=[
            DataRequired(message="New password is required."),
            validate_password_strength,
        ],
    )
    confirm_password = PasswordField(
        "Confirm New Password",
        validators=[
            DataRequired(message="Please confirm your new password."),
            EqualTo("new_password", message="Passwords must match."),
        ],
    )
    submit = SubmitField("Reset Password")
