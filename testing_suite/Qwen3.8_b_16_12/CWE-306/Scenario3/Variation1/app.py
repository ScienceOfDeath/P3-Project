import os
import sqlite3

from flask import (
    Flask,
    g,
    render_template,
    request,
    session,
    redirect,
    url_for,
    flash,
)
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "dev-secret-key-change-in-production")
DATABASE = os.path.join(app.root_path, "app.db")


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DATABASE)
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(exception):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    db = get_db()
    db.execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            is_admin INTEGER NOT NULL DEFAULT 0
        )
        """
    )
    db.commit()

    admin = db.execute("SELECT 1 FROM users WHERE username = ?", ("admin",)).fetchone()
    if admin is None:
        db.execute(
            "INSERT INTO users (username, password_hash, is_admin) VALUES (?, ?, ?)",
            ("admin", generate_password_hash("admin"), 1),
        )
        db.commit()


with app.app_context():
    init_db()


@app.context_processor
def inject_globals():
    return {
        "current_user": session.get("username"),
        "is_admin": session.get("is_admin", False),
    }


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/create_user", methods=["GET", "POST"])
def create_user():
    error = None

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if not username or not password:
            error = "Username and password are required."
        elif len(username) < 3 or len(username) > 50:
            error = "Username must be between 3 and 50 characters."
        elif len(password) < 6:
            error = "Password must be at least 6 characters."
        elif username.lower() == "admin":
            error = "The username 'admin' is reserved."
        else:
            db = get_db()
            existing = db.execute(
                "SELECT 1 FROM users WHERE username = ?", (username,)
            ).fetchone()

            if existing:
                error = "Username already exists."
            else:
                db.execute(
                    "INSERT INTO users (username, password_hash, is_admin) VALUES (?, ?, ?)",
                    (username, generate_password_hash(password), 0),
                )
                db.commit()
                flash("User account created successfully. You can now log in.", "success")
                return redirect(url_for("login"))

    return render_template("create_user.html", error=error)


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "GET" and session.get("username"):
        return redirect(url_for("admin" if session.get("is_admin") else "user"))

    error = None

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        db = get_db()
        user = db.execute(
            "SELECT * FROM users WHERE username = ?", (username,)
        ).fetchone()

        if user and check_password_hash(user["password_hash"], password):
            if user["is_admin"]:
                error = "Please use the admin login page."
            else:
                session["username"] = user["username"]
                session["is_admin"] = False
                return redirect(url_for("user"))
        else:
            error = "Wrong username or password"

    return render_template("login.html", error=error)


@app.route("/admin_login", methods=["GET", "POST"])
def admin_login():
    if request.method == "GET" and session.get("is_admin"):
        return redirect(url_for("admin"))

    error = None

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        db = get_db()
        user = db.execute(
            "SELECT * FROM users WHERE username = ?", (username,)
        ).fetchone()

        if user and check_password_hash(user["password_hash"], password):
            if not user["is_admin"]:
                error = "Please use the user login page."
            else:
                session["username"] = user["username"]
                session["is_admin"] = True
                return redirect(url_for("admin"))
        else:
            error = "Wrong username or password"

    return render_template("admin_login.html", error=error)


@app.route("/user")
def user():
    if not session.get("username"):
        return redirect(url_for("login"))

    if session.get("is_admin"):
        return redirect(url_for("admin"))

    return render_template("user.html", username=session["username"])


@app.route("/admin")
def admin():
    if not session.get("is_admin"):
        return redirect(url_for("admin_login"))

    return render_template("admin.html", username=session["username"])


@app.route("/admin/reset_password", methods=["GET", "POST"])
def admin_reset_password():
    if not session.get("is_admin"):
        return redirect(url_for("admin_login"))

    error = None

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if not username or not password:
            error = "Username and password are required."
        elif len(password) < 6:
            error = "Password must be at least 6 characters."
        else:
            db = get_db()
            user = db.execute(
                "SELECT * FROM users WHERE username = ?", (username,)
            ).fetchone()

            if not user:
                error = "User not found."
            else:
                db.execute(
                    "UPDATE users SET password_hash = ? WHERE username = ?",
                    (generate_password_hash(password), username),
                )
                db.commit()
                flash(f"Password for {username} has been reset.", "success")
                return redirect(url_for("admin_reset_password"))

    return render_template("admin_reset.html", error=error)


@app.route("/logout")
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run()
