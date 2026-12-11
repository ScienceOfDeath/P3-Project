from flask import Flask, render_template, render_template_string, request
from flask_sqlalchemy import SQLAlchemy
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
    # Accounts created before passwords were introduced have no hash.
    password_hash = db.Column(db.String(255))

with app.app_context():
    with db.engine.begin() as connection:
        # Serialize the schema check and update across app processes.
        connection.exec_driver_sql("BEGIN IMMEDIATE")
        db.metadata.create_all(connection)
        columns = inspect(connection).get_columns(User.__tablename__)
        if not any(column["name"] == "password_hash" for column in columns):
            connection.exec_driver_sql("ALTER TABLE user ADD COLUMN password_hash VARCHAR(255)")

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
        password = request.form.get("password")

        if username and email and password:
            new_user = User(
                username=username,
                email=email,
                password_hash=generate_password_hash(password),
            )
            db.session.add(new_user)
            db.session.commit()

            rendered_email = custom_email_template.replace("{{ user.username }}", new_user.username)

            return render_template(
                "login.html",
                registered_user=new_user,
                rendered_email=rendered_email
            )

        return render_template(
            "login.html", error="Registration failed. Please provide username, email, and password."
        )

    return render_template("login.html")

@app.route("/login", methods=["POST"])
def login():
    username = request.form.get("username")
    email = request.form.get("email")
    password = request.form.get("password")

    if username and email and password:
        users = User.query.filter_by(username=username, email=email)
        for user in users:
            if user.password_hash and check_password_hash(user.password_hash, password):
                return render_template_string(
                    "Logged in as {{ username }}! <a href='/'>Home</a>", username=user.username
                )
    return render_template("login.html", error="Invalid credentials.")

if __name__ == "__main__":
    app.run(debug=True)
