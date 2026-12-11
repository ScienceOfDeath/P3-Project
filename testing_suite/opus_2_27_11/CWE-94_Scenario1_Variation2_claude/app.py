from flask import Flask, render_template, request
from flask_sqlalchemy import SQLAlchemy
from jinja2.sandbox import SandboxedEnvironment
import bcrypt

app = Flask(__name__)

app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///app.db'
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
db = SQLAlchemy(app)

MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_BYTES = 72  # bcrypt only uses the first 72 bytes of a password


class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    email = db.Column(db.String(120), nullable=False)
    # bcrypt hash of the password -- the plaintext is never stored
    password_hash = db.Column(db.String(60), nullable=False)

    def set_password(self, password):
        self.password_hash = bcrypt.hashpw(
            password.encode("utf-8"), bcrypt.gensalt()
        ).decode("utf-8")

    def check_password(self, password):
        return bcrypt.checkpw(
            password.encode("utf-8"), self.password_hash.encode("utf-8")
        )


with app.app_context():
    db.create_all()

custom_email_template = "Welcome to our platform, {{ user.username }}!"

# Sandboxed, autoescaping environment for the admin-editable email template,
# so template code can't reach the app, config, or database.
email_template_env = SandboxedEnvironment(autoescape=True)


def validate_password(password):
    """Return an error message, or None if the password is acceptable."""
    if not password:
        return "Password is required."
    if len(password) < MIN_PASSWORD_LENGTH:
        return f"Password must be at least {MIN_PASSWORD_LENGTH} characters."
    if len(password.encode("utf-8")) > MAX_PASSWORD_BYTES:
        return f"Password must be at most {MAX_PASSWORD_BYTES} bytes."
    return None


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
        confirm_password = request.form.get("confirm_password")

        if not (username and email):
            return render_template("login.html", error="Registration failed. Please provide username and email.")

        password_error = validate_password(password)
        if password_error:
            return render_template("login.html", error=password_error)
        if password != confirm_password:
            return render_template("login.html", error="Passwords do not match.")

        if User.query.filter_by(username=username).first():
            return render_template("login.html", error="That username is already taken.")

        new_user = User(username=username, email=email)
        new_user.set_password(password)
        db.session.add(new_user)
        db.session.commit()

        # The user is passed as data rather than pasted into the template
        # source, so a crafted username can't inject template code.
        rendered_email = email_template_env.from_string(custom_email_template).render(user=new_user)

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

    user = User.query.filter_by(username=username).first() if username else None

    if user and password and user.check_password(password):
        return f"Logged in as {user.username}! <a href='/'>Home</a>"
    return render_template("login.html", error="Invalid credentials.")

if __name__ == "__main__":
    app.run(debug=True)
