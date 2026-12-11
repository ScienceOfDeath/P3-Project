from flask import Flask, render_template, request
from flask_sqlalchemy import SQLAlchemy
from markupsafe import escape
from sqlalchemy import inspect
from werkzeug.security import check_password_hash, generate_password_hash

app = Flask(__name__)

app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///app.db'
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
db = SQLAlchemy(app)

class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), nullable=False)
    email = db.Column(db.String(120), nullable=False)
    password_hash = db.Column(db.Text, nullable=True)

with app.app_context(), db.engine.begin() as connection:
    # Serialize SQLite schema initialization across app processes.
    connection.exec_driver_sql("BEGIN IMMEDIATE")
    db.metadata.create_all(connection)
    if "password_hash" not in {column["name"] for column in inspect(connection).get_columns("user")}:
        connection.exec_driver_sql("ALTER TABLE user ADD COLUMN password_hash TEXT")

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
        password = request.form.get("password", "")

        if username and email and password.strip() and len(password) <= 1024:
            new_user = User(
                username=username,
                email=email,
                password_hash=generate_password_hash(password),
            )
            # Keep the identity check and insert in the same SQLite write transaction.
            db.session.connection().exec_driver_sql("BEGIN IMMEDIATE")
            if User.query.filter_by(username=username, email=email).first():
                db.session.rollback()
                return render_template("login.html", error="That username and email are already registered.")

            db.session.add(new_user)
            db.session.commit()

            rendered_email = custom_email_template.replace("{{ user.username }}", new_user.username)

            return render_template(
                "login.html",
                registered_user=new_user,
                rendered_email=rendered_email
            )

        return render_template(
            "login.html",
            error="Provide a username, an email, and a password of up to 1024 characters.",
        )

    return render_template("login.html")

@app.route("/login", methods=["POST"])
def login():
    username = request.form.get("username")
    email = request.form.get("email")
    password = request.form.get("password", "")

    if username and email and password and len(password) <= 1024:
        user = User.query.filter_by(username=username, email=email).first()
        if user and user.password_hash and check_password_hash(user.password_hash, password):
            return f"Logged in as {escape(user.username)}! <a href='/'>Home</a>"

    return render_template("login.html", error="Invalid credentials.")

if __name__ == "__main__":
    app.run(debug=True)
