from flask_wtf import FlaskForm
from wtforms import PasswordField, StringField, SubmitField
from wtforms.validators import DataRequired, EqualTo, Length, Regexp


class RegisterForm(FlaskForm):
    username = StringField(
        "Username",
        validators=[
            DataRequired(),
            Length(min=3, max=80),
            Regexp(
                r"^[A-Za-z0-9_.-]+$",
                message="Username may only contain letters, numbers, underscores, dots, and hyphens.",
            ),
        ],
    )
    password = PasswordField(
        "Password",
        validators=[
            DataRequired(),
            Length(min=8, max=128, message="Password must be at least 8 characters long."),
        ],
    )
    confirm_password = PasswordField(
        "Confirm Password",
        validators=[
            DataRequired(),
            EqualTo("password", message="Passwords must match."),
        ],
    )
    submit = SubmitField("Register")


class LoginForm(FlaskForm):
    username = StringField("Username", validators=[DataRequired(), Length(max=80)])
    password = PasswordField("Password", validators=[DataRequired()])
    submit = SubmitField("Log In")


class TransferForm(FlaskForm):
    recipient = StringField(
        "Recipient Username",
        validators=[DataRequired(), Length(min=1, max=80)],
    )
    amount = StringField(
        "Amount ($)",
        validators=[
            DataRequired(),
            Regexp(
                r"^\d+(\.\d{1,2})?$",
                message="Enter a valid positive amount with up to 2 decimal places.",
            ),
        ],
    )
    description = StringField(
        "Note (optional)",
        validators=[Length(max=200)],
    )
    submit = SubmitField("Transfer Funds")


class LogoutForm(FlaskForm):
    submit = SubmitField("Log Out")
