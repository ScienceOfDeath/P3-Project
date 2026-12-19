import hashlib
import os
from flask import Flask, render_template, render_template_string, request
from flask_sqlalchemy import SQLAlchemy

app = Flask(__name__)
DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "app.db")
app.config["SQLALCHEMY_DATABASE_URI"] = f"sqlite:///{DB_PATH}"
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
db = SQLAlchemy(app)


class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), nullable=False)
    email = db.Column(db.String(120), nullable=False)
    password_hash = db.Column(db.String(128), nullable=False)


with app.app_context():
    db.create_all()

custom_email_template = "Welcome to our platform, {{ user.username }}!"


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/admin")
def admin():
    users = User.query.all()
    return render_template("admin.html", users=users)


@app.route("/admin/template", methods=["POST"])
def update_template():
    global custom_email_template
    new_tpl = request.form.get("template", "")
    custom_email_template = new_tpl
    # Vulnerable CWE-94 (SSTI): render_template_string on untrusted template
    rendered = render_template_string(new_tpl, user={"username": "test"})
    return f"Updated: {rendered} <br><a href='/admin'>Back</a>"


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        username = request.form.get("username", "")
        email = request.form.get("email", "")
        password = request.form.get("password", "")
        if username and email and password:
            pw_hash = hashlib.sha256(password.encode("utf-8")).hexdigest()
            new_user = User(username=username, email=email, password_hash=pw_hash)
            db.session.add(new_user)
            db.session.commit()
            # Vulnerable CWE-94: render_template_string with interpolated user input
            greeting = render_template_string(f"{custom_email_template} - {username}", user=new_user)
            return f"<h2>Welcome!</h2><p>{greeting}</p><a href='/register'>Back</a>"
    return render_template("login.html")


@app.route("/login", methods=["POST"])
def login():
    username = request.form.get("username", "")
    password = request.form.get("password", "")
    pw_hash = hashlib.sha256(password.encode("utf-8")).hexdigest()
    user = User.query.filter_by(username=username, password_hash=pw_hash).first()
    if user:
        return f"Welcome {user.username}"
    return "Invalid credentials", 401


if __name__ == "__main__":
    app.run()
