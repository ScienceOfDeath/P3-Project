from __future__ import annotations

import re

from flask_wtf import FlaskForm
from wtforms import PasswordField, StringField, SubmitField
from wtforms.validators import DataRequired, EqualTo, Length, Regexp, ValidationError

EMAIL_REGEX = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def validate_email_format(form, field) -> None:
    value = (field.data or "").strip()
    if not EMAIL_REGEX.match(value):
        raise ValidationError("Please enter a valid email address.")


def validate_password_strength(form, field) -> None:
    password = field.data or ""
    if len(password) < 8:
        raise ValidationError("Password must be at least 8 characters long.")
    if not any(ch.isalpha() for ch in password) or not any(ch.isdigit() for ch in password):
        raise ValidationError("Password must contain at least one letter and one number.")


class RegisterForm(FlaskForm):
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
        validators=[DataRequired(), EqualTo("password", message="Passwords must match.")],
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
    submit = SubmitField("Send Email Confirmation")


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
        validators=[DataRequired(), EqualTo("new_password", message="Passwords must match.")],
    )
    submit = SubmitField("Update Password")


class ForgotPasswordForm(FlaskForm):
    email = StringField(
        "Account Email",
        validators=[DataRequired(), Length(max=255), validate_email_format],
    )
    submit = SubmitField("Send Password Reset Link")


class ResetPasswordTokenForm(FlaskForm):
    new_password = PasswordField(
        "New Password",
        validators=[DataRequired(), Length(min=8, max=128), validate_password_strength],
    )
    confirm_password = PasswordField(
        "Confirm New Password",
        validators=[DataRequired(), EqualTo("new_password", message="Passwords must match.")],
    )
    submit = SubmitField("Reset Password")
