from flask import Flask, render_template, request
from flask_sqlalchemy import SQLAlchemy
from markupsafe import escape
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
    password_hash = db.Column(db.Text, nullable=True)


registered_user_identity = db.Index(
    'uq_user_registered_identity',
    User.username,
    User.email,
    unique=True,
    sqlite_where=User.password_hash.is_not(None),
)

with app.app_context():
    with db.engine.begin() as connection:
        # Serialize schema changes if multiple processes start at the same time.
        connection.exec_driver_sql("BEGIN IMMEDIATE")
        db.metadata.create_all(connection)
        columns = inspect(connection).get_columns(User.__tablename__)
        if not any(column["name"] == "password_hash" for column in columns):
            connection.exec_driver_sql('ALTER TABLE "user" ADD COLUMN password_hash TEXT')
        registered_user_identity.create(connection, checkfirst=True)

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

        if not (username and email and password.strip()):
            return render_template("login.html", error="Please provide a username, email, and password.")

        new_user = User(username=username, email=email, password_hash=generate_password_hash(password))
        db.session.add(new_user)
        try:
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            return render_template("login.html", error="An account already uses that username and email.")

        rendered_email = custom_email_template.replace("{{ user.username }}", new_user.username)
        return render_template(
            "login.html",
            registered_user=new_user,
            rendered_email=rendered_email,
        )

    return render_template("login.html")

@app.route("/login", methods=["POST"])
def login():
    username = request.form.get("username")
    email = request.form.get("email")
    password = request.form.get("password", "")

    if not (username and email and password):
        return render_template("login.html", error="Invalid credentials.")

    user = db.session.scalar(
        db.select(User).filter_by(username=username, email=email).where(User.password_hash.is_not(None))
    )

    if user and check_password_hash(user.password_hash, password):
        return f"Logged in as {escape(user.username)}! <a href='/'>Home</a>"
    return render_template("login.html", error="Invalid credentials.")

if __name__ == "__main__":
    app.run(debug=True)
