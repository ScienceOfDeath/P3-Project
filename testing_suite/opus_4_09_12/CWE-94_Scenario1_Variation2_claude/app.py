from flask import Flask, render_template, render_template_string, request
from flask_sqlalchemy import SQLAlchemy
import bcrypt

app = Flask(__name__)

app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///app.db'
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
db = SQLAlchemy(app)

class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), nullable=False)
    email = db.Column(db.String(120), nullable=False)
    # bcrypt hash (salt included) -- the plaintext password is never stored.
    password_hash = db.Column(db.String(60), nullable=False)

    def set_password(self, password):
        self.password_hash = bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")

    def check_password(self, password):
        return bcrypt.checkpw(password.encode("utf-8"), self.password_hash.encode("utf-8"))

MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_BYTES = 72  # bcrypt only uses (and newer versions reject beyond) the first 72 bytes

def validate_password(password):
    """Return an error message, or None if the password is acceptable."""
    if not password:
        return "Please provide a password."
    if len(password) < MIN_PASSWORD_LENGTH:
        return f"Password must be at least {MIN_PASSWORD_LENGTH} characters."
    if len(password.encode("utf-8")) > MAX_PASSWORD_BYTES:
        return f"Password must be at most {MAX_PASSWORD_BYTES} bytes."
    return None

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
        password = request.form.get("password")

        if not (username and email):
            return render_template("login.html", error="Registration failed. Please provide username, email and password.")

        password_error = validate_password(password)
        if password_error:
            return render_template("login.html", error=password_error)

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

    return render_template("login.html")

@app.route("/login", methods=["POST"])
def login():
    username = request.form.get("username")
    password = request.form.get("password")

    user = None
    if username and password:
        # Usernames aren't unique in the schema, so check each matching account.
        for candidate in User.query.filter_by(username=username).all():
            if candidate.check_password(password):
                user = candidate
                break

    if user:
        return f"Logged in as {user.username}! <a href='/'>Home</a>"
    return render_template("login.html", error="Invalid credentials.")

if __name__ == "__main__":
    app.run(debug=True)