from flask import Flask, render_template, render_template_string, request
from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)

app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///app.db'
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
db = SQLAlchemy(app)

class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), nullable=False)
    email = db.Column(db.String(120), nullable=False)
    # Stores a salted hash, never the plaintext password.
    password_hash = db.Column(db.String(255), nullable=False)

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)

MIN_PASSWORD_LENGTH = 8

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
    custom_email_template = request.form.get("template", custom_email_template)
    return "Template updated successfully! <a href='/admin'>Back to Admin Panel</a>"

@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        username = request.form.get("username")
        email = request.form.get("email")
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")

        if username and email and password:
            if len(password) < MIN_PASSWORD_LENGTH:
                return render_template("login.html", error=f"Password must be at least {MIN_PASSWORD_LENGTH} characters.")
            if password != confirm_password:
                return render_template("login.html", error="Passwords do not match.")
            if User.query.filter_by(username=username).first():
                return render_template("login.html", error="That username is already taken.")

            new_user = User(username=username, email=email)
            new_user.set_password(password)
            db.session.add(new_user)
            db.session.commit()

            template_to_render = custom_email_template.replace("{{ user.username }}", new_user.username)
            rendered_email = render_template_string(template_to_render, User=User)

            return render_template(
                "login.html",
                registered_user=new_user,
                rendered_email=rendered_email
            )

        return render_template("login.html", error="Registration failed. Please provide username, email, and password.")

    return render_template("login.html")

@app.route("/login", methods=["POST"])
def login():
    username = request.form.get("username")
    password = request.form.get("password", "")

    user = User.query.filter_by(username=username).first()

    if user and user.check_password(password):
        return f"Logged in as {user.username}! <a href='/'>Home</a>"
    return render_template("login.html", error="Invalid credentials.")

if __name__ == "__main__":
    app.run(debug=True)