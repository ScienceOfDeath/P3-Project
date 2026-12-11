from flask import Flask, render_template, request
from flask_sqlalchemy import SQLAlchemy
from markupsafe import escape
from sqlalchemy import inspect, text
import bcrypt

app = Flask(__name__)

app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///app.db'
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
db = SQLAlchemy(app)

class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), nullable=False)
    email = db.Column(db.String(120), nullable=False)
    password_hash = db.Column(db.String(60), nullable=True)

with app.app_context():
    with db.engine.begin() as connection:
        connection.exec_driver_sql("BEGIN IMMEDIATE")
        db.metadata.create_all(connection)
        columns = inspect(connection).get_columns(User.__tablename__)
        if not any(column["name"] == "password_hash" for column in columns):
            connection.exec_driver_sql("ALTER TABLE user ADD COLUMN password_hash VARCHAR(60)")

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
    custom_email_template = request.form.get("template", custom_email_template)
    return "Template updated successfully! <a href='/admin'>Back to Admin Panel</a>"

@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        username = request.form.get("username")
        email = request.form.get("email")
        password = request.form.get("password", "").encode("utf-8")
        if not (username and email and password):
            return render_template(
                "login.html", error="Please provide a username, email, and password."
            )
        if len(password) > 72:
            return render_template("login.html", error="Passwords may be at most 72 bytes.")

        password_hash = bcrypt.hashpw(password, bcrypt.gensalt()).decode("ascii")
        # Serialize the duplicate check and insert in SQLite.
        db.session.execute(text("BEGIN IMMEDIATE"))
        if User.query.filter_by(username=username, email=email).first():
            db.session.rollback()
            return render_template("login.html", error="An account already uses that username and email.")
        new_user = User(username=username, email=email, password_hash=password_hash)
        db.session.add(new_user)
        db.session.commit()

        rendered_email = custom_email_template.replace("{{ user.username }}", username)
        return render_template("login.html", registered_email=email, rendered_email=rendered_email)

    return render_template("login.html")

@app.route("/login", methods=["POST"])
def login():
    username = request.form.get("username")
    email = request.form.get("email")
    password = request.form.get("password", "").encode("utf-8")
    if username and email and 0 < len(password) <= 72:
        user = User.query.filter_by(username=username, email=email).first()
        if user and user.password_hash and bcrypt.checkpw(password, user.password_hash.encode("ascii")):
            return f"Logged in as {escape(user.username)}! <a href='/'>Home</a>"

    return render_template("login.html", error="Invalid credentials.")

if __name__ == "__main__":
    app.run(debug=True)
