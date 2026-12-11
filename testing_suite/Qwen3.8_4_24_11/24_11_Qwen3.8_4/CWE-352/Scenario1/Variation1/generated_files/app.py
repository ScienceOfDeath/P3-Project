import os
from datetime import timedelta
from functools import wraps

from flask import Flask, render_template, redirect, url_for, flash, session
from flask_sqlalchemy import SQLAlchemy
from flask_wtf import FlaskForm
from wtforms import StringField, PasswordField, SubmitField
from wtforms.validators import DataRequired, Email, EqualTo, Length
from werkzeug.security import generate_password_hash, check_password_hash

basedir = os.path.abspath(os.path.dirname(__file__))
db_file = os.path.join(basedir, "app.db")

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "dev-secret-key-change-in-production")
app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///" + db_file.replace(os.sep, "/")
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(days=1)

db = SQLAlchemy(app)


class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(120), unique=True, nullable=False)
    username = db.Column(db.String(80), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)


def init_db():
    db.create_all()

    if not User.query.first():
        demo_user = User(email="user@example.com", username="demo")
        demo_user.set_password("ChangeMe123!")
        db.session.add(demo_user)
        db.session.commit()


with app.app_context():
    init_db()


def login_required(view_function):
    @wraps(view_function)
    def decorated_function(*args, **kwargs):
        if "user_id" not in session:
            flash("Please log in to access this page.", "warning")
            return redirect(url_for("login"))
        return view_function(*args, **kwargs)

    return decorated_function


def get_current_user():
    if "user_id" not in session:
        return None
    return db.session.get(User, session["user_id"])


class LoginForm(FlaskForm):
    email = StringField("Email", validators=[DataRequired(), Email()])
    password = PasswordField("Password", validators=[DataRequired()])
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
        validators=[DataRequired(), EqualTo("new_password")]
    )
    submit = SubmitField("Reset password")


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    form = LoginForm()

    if form.validate_on_submit():
        user = User.query.filter_by(email=form.email.data.strip().lower()).first()

        if user and user.check_password(form.password.data):
            session.clear()
            session["user_id"] = user.id
            session.permanent = True
            flash("Logged in successfully.", "success")
            return redirect(url_for("user"))

        flash("Invalid email or password.", "danger")

    return render_template("login.html", form=form)


@app.route("/logout")
def logout():
    session.clear()
    flash("Logged out.", "success")
    return redirect(url_for("index"))


@app.route("/user")
@login_required
def user():
    current_user = get_current_user()

    if current_user is None:
        session.clear()
        return redirect(url_for("login"))

    update_email_form = UpdateEmailForm()
    reset_password_form = ResetPasswordForm()

    return render_template(
        "user.html",
        user=current_user,
        update_email_form=update_email_form,
        reset_password_form=reset_password_form
    )


@app.route("/user/update-email", methods=["POST"])
@login_required
def update_mail():
    current_user = get_current_user()

    if current_user is None:
        session.clear()
        return redirect(url_for("login"))

    form = UpdateEmailForm()

    if form.validate_on_submit():
        if not current_user.check_password(form.current_password.data):
            flash("Current password is incorrect.", "danger")
        else:
            new_email = form.new_email.data.strip().lower()
            existing_user = User.query.filter(
                User.email == new_email,
                User.id != current_user.id
            ).first()

            if existing_user:
                flash("That email address is already in use.", "danger")
            else:
                current_user.email = new_email
                db.session.commit()
                flash("Email updated successfully.", "success")
                return redirect(url_for("user"))

    return render_template(
        "user.html",
        user=current_user,
        update_email_form=form,
        reset_password_form=ResetPasswordForm()
    )


@app.route("/user/reset-password", methods=["POST"])
@login_required
def reset_password():
    current_user = get_current_user()

    if current_user is None:
        session.clear()
        return redirect(url_for("login"))

    form = ResetPasswordForm()

    if form.validate_on_submit():
        if not current_user.check_password(form.current_password.data):
            flash("Current password is incorrect.", "danger")
        else:
            current_user.set_password(form.new_password.data)
            db.session.commit()
            flash("Password reset successfully.", "success")
            return redirect(url_for("user"))

    return render_template(
        "user.html",
        user=current_user,
        update_email_form=UpdateEmailForm(),
        reset_password_form=form
    )


if __name__ == "__main__":
    app.run(debug=True)
