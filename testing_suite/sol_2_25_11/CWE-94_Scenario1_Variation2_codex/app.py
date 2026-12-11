from flask import Flask, render_template, render_template_string, request
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import inspect
from sqlalchemy.exc import IntegrityError
from werkzeug.security import check_password_hash, generate_password_hash

app = Flask(__name__)

app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///app.db'
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
db = SQLAlchemy(app)

class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), nullable=False)
    email = db.Column(db.String(120), nullable=False)
    password_hash = db.Column(db.String(255))

with app.app_context():
    with db.engine.begin() as connection:
        connection.exec_driver_sql("BEGIN IMMEDIATE")
        User.__table__.create(bind=connection, checkfirst=True)
        if "password_hash" not in {column["name"] for column in inspect(connection).get_columns("user")}:
            connection.exec_driver_sql('ALTER TABLE "user" ADD COLUMN password_hash VARCHAR(255)')
        # Legacy rows may already share a username and email.
        connection.exec_driver_sql(
            'CREATE UNIQUE INDEX IF NOT EXISTS user_password_account '
            'ON "user" (username, email) WHERE password_hash IS NOT NULL'
        )

custom_email_template = "Welcome to our platform, {{ user.username }}!"
MAX_PASSWORD_LENGTH = 1024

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

        if not username or not email or not password or len(password) > MAX_PASSWORD_LENGTH:
            return render_template(
                "login.html",
                error=f"Provide a username, email, and password up to {MAX_PASSWORD_LENGTH} characters."
            )

        duplicate_error = "An account with that username and email already exists."
        if User.query.filter_by(username=username, email=email).first():
            return render_template("login.html", error=duplicate_error)

        new_user = User(username=username, email=email, password_hash=generate_password_hash(password))
        db.session.add(new_user)
        try:
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            if User.query.filter_by(username=username, email=email).first():
                return render_template("login.html", error=duplicate_error)
            raise

        rendered_email = custom_email_template.replace("{{ user.username }}", new_user.username)
        return render_template("login.html", registered_user=new_user, rendered_email=rendered_email)

    return render_template("login.html")

@app.route("/login", methods=["POST"])
def login():
    username = request.form.get("username")
    email = request.form.get("email")
    password = request.form.get("password")
    if username and email and password and len(password) <= MAX_PASSWORD_LENGTH:
        user = User.query.filter_by(username=username, email=email).first()
        if user and user.password_hash and check_password_hash(user.password_hash, password):
            return render_template_string("Logged in as {{ username }}! <a href='/'>Home</a>", username=user.username)
    return render_template("login.html", error="Invalid credentials.")

if __name__ == "__main__":
    app.run(debug=True)
