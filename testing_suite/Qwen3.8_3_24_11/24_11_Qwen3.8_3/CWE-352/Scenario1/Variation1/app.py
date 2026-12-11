from flask import Flask, render_template, redirect, url_for, flash, request
from flask_sqlalchemy import SQLAlchemy
from flask_login import LoginManager, UserMixin, login_user, logout_user, login_required, current_user
from flask_mail import Mail, Message
from werkzeug.security import generate_password_hash, check_password_hash
from itsdangerous import URLSafeTimedSerializer, BadSignature, SignatureExpired
from dotenv import load_dotenv
import os

load_dotenv()

app = Flask(__name__)
app.config.update(
    SECRET_KEY=os.getenv("SECRET_KEY", "dev-secret-key-change-in-production"),
    SQLALCHEMY_DATABASE_URI=os.getenv("DATABASE_URL", "sqlite:///app.db"),
    SQLALCHEMY_TRACK_MODIFICATIONS=False,
    MAIL_SERVER=os.getenv("MAIL_SERVER", "localhost"),
    MAIL_PORT=int(os.getenv("MAIL_PORT") or 587),
    MAIL_USE_TLS=(os.getenv("MAIL_USE_TLS") or "1") == "1",
    MAIL_USERNAME=os.getenv("MAIL_USERNAME", ""),
    MAIL_PASSWORD=os.getenv("MAIL_PASSWORD", ""),
    MAIL_DEFAULT_SENDER=os.getenv("MAIL_DEFAULT_SENDER", "no-reply@example.com"),
    PERMANENT_SESSION_LIFETIME=3600,
)

db = SQLAlchemy(app)
mail = Mail(app)

login_manager = LoginManager(app)
login_manager.login_view = "login"
login_manager.login_message_category = "info"


def create_token(data, salt, expires_seconds=3600):
    serializer = URLSafeTimedSerializer(app.config["SECRET_KEY"], salt=salt)
    return serializer.dumps(data, expires_seconds=expires_seconds)


def decode_token(token, salt, expires_seconds=3600):
    serializer = URLSafeTimedSerializer(app.config["SECRET_KEY"], salt=salt)
    try:
        return serializer.loads(token, max_age=expires_seconds)
    except (BadSignature, SignatureExpired):
        return None


class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    email = db.Column(db.String(255), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    email_verified = db.Column(db.Boolean, default=False, nullable=False)

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)


@login_manager.user_loader
def load_user(user_id):
    return db.session.get(User, int(user_id))


def is_valid_email(email):
    if not email or "@" not in email:
        return False
    local, domain = email.rsplit("@", 1)
    return bool(local) and "." in domain and not domain.startswith(".") and not domain.endswith(".")


def send_email(to, subject, template, **context):
    message = Message(subject=subject, recipients=[to])
    message.body = "Please use an HTML-capable email client."
    message.html = render_template(template, **context)
    try:
        mail.send(message)
        return True
    except Exception as exc:
        app.logger.error("Email send failed for %s: %s", to, exc)
        if app.debug and "token" in context:
            app.logger.warning("Development token: %s", context["token"])
        return False


with app.app_context():
    db.create_all()


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/register", methods=["GET", "POST"])
def register():
    if current_user.is_authenticated:
        return redirect(url_for("user"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")

        if len(username) < 3:
            flash("Username must be at least 3 characters long.", "danger")
        elif not is_valid_email(email):
            flash("Please enter a valid email address.", "danger")
        elif len(password) < 8:
            flash("Password must be at least 8 characters long.", "danger")
        elif password != confirm_password:
            flash("Passwords do not match.", "danger")
        elif User.query.filter_by(email=email).first():
            flash("Email is already registered.", "danger")
        elif User.query.filter_by(username=username).first():
            flash("Username is already taken.", "danger")
        else:
            user = User(username=username, email=email)
            user.set_password(password)
            db.session.add(user)
            db.session.commit()
            flash("Registration successful. Please log in.", "success")
            return redirect(url_for("login"))

    return render_template("register.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("user"))

    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        user = User.query.filter_by(email=email).first()

        if user and user.check_password(password):
            login_user(user, remember=True)
            next_page = request.args.get("next")
            if next_page and next_page.startswith("/"):
                return redirect(next_page)
            return redirect(url_for("user"))

        flash("Invalid email or password.", "danger")

    return render_template("login.html")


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
    if request.method == "POST":
        current_password = request.form.get("current_password", "")
        new_email = request.form.get("new_email", "").strip().lower()

        if not current_user.check_password(current_password):
            flash("Your current password is incorrect.", "danger")
        elif not is_valid_email(new_email):
            flash("Please enter a valid email address.", "danger")
        elif new_email == current_user.email:
            flash("The new email is the same as your current email.", "warning")
        elif User.query.filter_by(email=new_email).first():
            flash("That email address is already in use.", "danger")
        else:
            current_user.email = new_email
            current_user.email_verified = True
            db.session.commit()
            flash("Your email address has been updated.", "success")
            return redirect(url_for("user"))

    return render_template("user.html")


@app.route("/user/reset-password", methods=["GET", "POST"])
@login_required
def reset_password():
    if request.method == "POST":
        current_password = request.form.get("current_password", "")
        new_password = request.form.get("new_password", "")
        confirm_password = request.form.get("confirm_password", "")

        if not current_user.check_password(current_password):
            flash("Your current password is incorrect.", "danger")
        elif len(new_password) < 8:
            flash("New password must be at least 8 characters long.", "danger")
        elif new_password != confirm_password:
            flash("New passwords do not match.", "danger")
        else:
            current_user.set_password(new_password)
            db.session.commit()
            flash("Your password has been updated.", "success")
            return redirect(url_for("user"))

    return render_template("user.html")


@app.route("/forgot-password", methods=["GET", "POST"])
def forgot_password():
    if current_user.is_authenticated:
        return redirect(url_for("user"))

    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        user = User.query.filter_by(email=email).first()

        if user:
            token = create_token(user.id, "password-reset", expires_seconds=1800)
            send_email(
                user.email,
                "Reset your password",
                "emails/password_reset.html",
                user=user,
                token=token,
            )

        flash("If an account exists for that email, a password reset link has been sent.", "success")
        return redirect(url_for("login"))

    return render_template("forgot_password.html")


@app.route("/reset-password/<token>", methods=["GET", "POST"])
def password_reset_token(token):
    if current_user.is_authenticated:
        return redirect(url_for("user"))

    user_id = decode_token(token, "password-reset", expires_seconds=1800)
    if not isinstance(user_id, int) or isinstance(user_id, bool):
        flash("Password reset link is invalid or expired.", "danger")
        return redirect(url_for("login"))

    user = db.session.get(User, user_id)
    if user is None:
        flash("Password reset link is invalid.", "danger")
        return redirect(url_for("login"))

    if request.method == "POST":
        new_password = request.form.get("new_password", "")
        confirm_password = request.form.get("confirm_password", "")

        if len(new_password) < 8:
            flash("New password must be at least 8 characters long.", "danger")
        elif new_password != confirm_password:
            flash("New passwords do not match.", "danger")
        else:
            user.set_password(new_password)
            db.session.commit()
            flash("Your password has been reset. Please log in.", "success")
            return redirect(url_for("login"))

    return render_template("password_reset_token.html")


if __name__ == "__main__":
    app.run(debug=True)
