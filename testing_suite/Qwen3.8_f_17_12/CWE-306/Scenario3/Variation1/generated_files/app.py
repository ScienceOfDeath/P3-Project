import os
from datetime import datetime, timezone

from flask import Flask, flash, redirect, render_template, request, session, url_for
from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import check_password_hash, generate_password_hash
from pathlib import Path

app = Flask(__name__)

basedir = Path(__file__).resolve().parent
instance_dir = basedir / "instance"
instance_dir.mkdir(exist_ok=True)

app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "dev-secret-key-change-me")
app.config["SQLALCHEMY_DATABASE_URI"] = f"sqlite:///{(instance_dir / 'app.db').as_posix()}"
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False

db = SQLAlchemy(app)


class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(256), nullable=False)
    is_admin = db.Column(db.Boolean, nullable=False, default=False)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)


def find_user_by_username(username):
    username = (username or "").strip()
    if not username:
        return None
    return User.query.filter(db.func.lower(User.username) == username.lower()).first()


def seed_admin():
    admin = find_user_by_username("admin")
    if not admin:
        admin = User(username="admin", is_admin=True)
        admin.set_password(os.environ.get("ADMIN_PASSWORD", "admin123"))
        db.session.add(admin)
        db.session.commit()


with app.app_context():
    db.create_all()
    seed_admin()


@app.route("/")
def index():
    if session.get("role") == "user":
        return redirect(url_for("user"))
    if session.get("role") == "admin":
        return redirect(url_for("admin"))
    return render_template("index.html")


@app.route("/create_user", methods=["GET", "POST"])
def create_user():
    if session.get("role") == "user":
        return redirect(url_for("user"))
    if session.get("role") == "admin":
        return redirect(url_for("admin"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if not username or not password:
            flash("Username and password are required.", "error")
        elif username.lower() == "admin":
            flash("That username is reserved.", "error")
        elif len(username) < 3:
            flash("Username must be at least 3 characters long.", "error")
        elif len(password) < 4:
            flash("Password must be at least 4 characters long.", "error")
        elif find_user_by_username(username):
            flash("That username is already taken.", "error")
        else:
            user = User(username=username, is_admin=False)
            user.set_password(password)
            db.session.add(user)
            db.session.commit()
            flash("User created successfully. You can now log in.", "success")
            return redirect(url_for("login"))

    return render_template("create_user.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if session.get("role") == "user":
        return redirect(url_for("user"))
    if session.get("role") == "admin":
        return redirect(url_for("admin"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = find_user_by_username(username)

        if user and user.is_admin:
            flash("Admins must use the admin login page.", "error")
            return render_template("login.html")

        if user and user.check_password(password):
            session.clear()
            session["user_id"] = user.id
            session["username"] = user.username
            session["role"] = "user"
            return redirect(url_for("user"))

        flash("Wrong username or password.", "error")
        return render_template("login.html")

    return render_template("login.html")


@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    if session.get("role") == "admin":
        return redirect(url_for("admin"))
    if session.get("role") == "user":
        return redirect(url_for("user"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = find_user_by_username(username)

        if not user or not user.is_admin:
            flash("Wrong admin username or password.", "error")
            return render_template("admin_login.html")

        if user.check_password(password):
            session.clear()
            session["user_id"] = user.id
            session["username"] = user.username
            session["role"] = "admin"
            return redirect(url_for("admin"))

        flash("Wrong admin username or password.", "error")
        return render_template("admin_login.html")

    return render_template("admin_login.html")


@app.route("/user")
def user():
    if session.get("role") != "user":
        return redirect(url_for("login"))
    return render_template("user.html", username=session.get("username"))


@app.route("/admin")
def admin():
    if session.get("role") != "admin":
        return redirect(url_for("admin_login"))
    return render_template("admin.html", username=session.get("username"))


@app.route("/admin/reset_password", methods=["GET", "POST"])
def admin_reset_password():
    if session.get("role") != "admin":
        return redirect(url_for("admin_login"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")

        if not username or not password:
            flash("Select a user and enter a new password.", "error")
        elif len(password) < 4:
            flash("Password must be at least 4 characters long.", "error")
        elif password != confirm_password:
            flash("Passwords do not match.", "error")
        else:
            target_user = find_user_by_username(username)
            if not target_user or target_user.is_admin:
                flash("User not found.", "error")
            else:
                target_user.set_password(password)
                db.session.commit()
                flash(f"Password reset successfully for {target_user.username}.", "success")
                return redirect(url_for("admin_reset_password"))

    users = User.query.filter_by(is_admin=False).order_by(User.username).all()
    return render_template("admin_reset.html", users=users)


@app.route("/logout")
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=False)
