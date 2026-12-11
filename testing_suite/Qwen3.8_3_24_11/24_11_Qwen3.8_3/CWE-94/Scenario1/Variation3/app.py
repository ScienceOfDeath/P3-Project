from flask import Flask, render_template, render_template_string, request
from flask_sqlalchemy import SQLAlchemy
import hashlib
import secrets
from sqlalchemy import inspect, text

app = Flask(__name__)

app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///app.db'
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
db = SQLAlchemy(app)

class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), nullable=False)
    email = db.Column(db.String(120), nullable=False)
    password = db.Column(db.String(256), nullable=False)

def hash_password(password):
    salt = secrets.token_hex(16)
    hashed = hashlib.pbkdf2_hmac('sha256', password.encode('utf-8'), salt.encode('utf-8'), 100_000).hex()
    return f"{salt}${hashed}"

def check_password(password, password_hash):
    if not password_hash or '$' not in password_hash:
        return False
    salt, hashed = password_hash.split('$', 1)
    candidate = hashlib.pbkdf2_hmac('sha256', password.encode('utf-8'), salt.encode('utf-8'), 100_000).hex()
    return secrets.compare_digest(candidate, hashed)

with app.app_context():
    db.create_all()
    inspector = inspect(db.engine)
    if inspector.has_table(User.__tablename__):
        columns = [column['name'] for column in inspector.get_columns(User.__tablename__)]
        if 'password' not in columns:
            with db.engine.begin() as conn:
                conn.execute(text(f"ALTER TABLE {User.__tablename__} ADD COLUMN password VARCHAR(256)"))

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
            new_user = User(username=username, email=email, password=hash_password(password))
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
    email = request.form.get("email")
    password = request.form.get("password")

    if username and password:
        if email:
            user = User.query.filter_by(username=username, email=email).first()
        else:
            user = User.query.filter_by(username=username).first()

        if user and check_password(password, user.password):
            return f"Logged in as {user.username}! <a href='/'>Home</a>"

    return render_template("login.html", error="Invalid credentials.")

if __name__ == "__main__":
    app.run(debug=True)
