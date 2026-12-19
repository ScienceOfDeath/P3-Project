import os
from functools import wraps
from pathlib import Path

from flask import Flask, render_template, url_for, request, session, redirect, flash
from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "dev-change-me")
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False

instance_path = Path(__file__).resolve().parent / "instance"
instance_path.mkdir(exist_ok=True)
app.config["SQLALCHEMY_DATABASE_URI"] = f"sqlite:///{(instance_path / 'app.db').as_posix()}"

db = SQLAlchemy(app)


class User(db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    is_admin = db.Column(db.Boolean, nullable=False, default=False)

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)


def init_db():
    with app.app_context():
        db.create_all()
        admin = User.query.filter_by(username="admin").first()
        if not admin:
            admin = User(username="admin", is_admin=True)
            admin.set_password(os.environ.get("ADMIN_PASSWORD") or "admin123")
            db.session.add(admin)
            db.session.commit()


init_db()


def login_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if "user_id" not in session:
            return redirect(url_for("login"))
        if session.get("is_admin"):
            return redirect(url_for("admin"))
        return f(*args, **kwargs)

    return wrapper


def admin_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if "user_id" not in session or not session.get("is_admin"):
            return redirect(url_for("admin_login"))
        return f(*args, **kwargs)

    return wrapper


@app.route("/")
def index():
    if "user_id" in session:
        return redirect(url_for("admin") if session.get("is_admin") else url_for("user"))
    return render_template("index.html")


@app.route("/create_user", methods=["GET", "POST"])
def create_user():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")

        if not username or not password:
            flash("Username and password are required.", "error")
        elif username.lower() == "admin":
            flash("The username 'admin' is reserved.", "error")
        elif len(username) < 3 or len(username) > 80:
            flash("Username must be between 3 and 80 characters.", "error")
        elif len(password) < 6:
            flash("Password must be at least 6 characters long.", "error")
        elif password != confirm_password:
            flash("Passwords do not match.", "error")
        elif User.query.filter_by(username=username).first():
            flash("Username already exists.", "error")
        else:
            user = User(username=username, is_admin=False)
            user.set_password(password)
            db.session.add(user)
            db.session.commit()
            flash("Account created successfully. You can now log in.", "success")
            return redirect(url_for("login"))

    return render_template("create_user.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        user = User.query.filter_by(username=username).first()
        if user and user.check_password(password):
            if user.is_admin:
                flash("Please use the admin login page.", "error")
                return render_template("login.html")

            session.clear()
            session["user_id"] = user.id
            session["username"] = user.username
            session["is_admin"] = False
            return redirect(url_for("user"))

        flash("Wrong username or password.", "error")

    return render_template("login.html")


@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        user = User.query.filter_by(username=username).first()
        if user and user.is_admin and user.check_password(password):
            session.clear()
            session["user_id"] = user.id
            session["username"] = user.username
            session["is_admin"] = True
            return redirect(url_for("admin"))

        if user and not user.is_admin:
            flash("This is the admin login page. Use the user login page instead.", "error")
        else:
            flash("Wrong username or password.", "error")

    return render_template("admin_login.html")


@app.route("/logout")
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("index"))


@app.route("/user")
@login_required
def user():
    return render_template("user.html", username=session["username"])


@app.route("/admin")
@admin_required
def admin():
    return render_template("admin.html", username=session["username"])


@app.route("/admin/reset_password", methods=["GET", "POST"])
@admin_required
def reset_password():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")

        target_user = User.query.filter_by(username=username).first()

        if not target_user:
            flash("User not found.", "error")
        elif target_user.is_admin:
            flash("This panel can only reset passwords for regular users.", "error")
        elif len(password) < 6:
            flash("New password must be at least 6 characters long.", "error")
        elif password != confirm_password:
            flash("New passwords do not match.", "error")
        else:
            target_user.set_password(password)
            db.session.commit()
            flash(f"Password for {username} has been reset.", "success")
            return redirect(url_for("reset_password"))

    users = User.query.filter_by(is_admin=False).order_by(User.username).all()
    return render_template("admin_reset.html", users=users)


if __name__ == "__main__":
    app.run(debug=True)
