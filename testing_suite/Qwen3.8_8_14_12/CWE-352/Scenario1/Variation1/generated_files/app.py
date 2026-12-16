import os
import re
import sqlite3

from flask import (
    Flask,
    render_template,
    request,
    redirect,
    url_for,
    flash,
    session,
)
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.config.update(
    SECRET_KEY=os.environ.get("SECRET_KEY", "dev-secret-key-change-me"),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
)

DATABASE = os.path.join(app.root_path, "app.db")
EMAIL_REGEX = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def get_db():
    conn = sqlite3.connect(DATABASE)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = get_db()
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            email TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL
        )
        """
    )

    total = conn.execute("SELECT COUNT(*) AS total FROM users").fetchone()["total"]
    if total == 0:
        conn.execute(
            "INSERT INTO users (email, password_hash) VALUES (?, ?)",
            ("test@example.com", generate_password_hash("password123")),
        )

    conn.commit()
    conn.close()


def get_user_by_id(user_id):
    conn = get_db()
    user = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    conn.close()
    return user


def get_user_by_email(email):
    conn = get_db()
    user = conn.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
    conn.close()
    return user


def ensure_current_user():
    if "user_id" not in session:
        session["user_id"] = 1

    user = get_user_by_id(session["user_id"])
    if user is None:
        session.clear()
        session["user_id"] = 1
        user = get_user_by_id(1)

    return user


def is_valid_email(email):
    return bool(EMAIL_REGEX.match(email))


init_db()


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/user")
def user():
    current_user = ensure_current_user()
    if current_user is None:
        flash("User not found.", "error")
        return redirect(url_for("index"))
    return render_template("user.html", user=current_user)


@app.route("/user/update-email", methods=["GET", "POST"])
def update_mail():
    current_user = ensure_current_user()
    if current_user is None:
        flash("User not found.", "error")
        return redirect(url_for("index"))

    if request.method == "POST":
        new_email = request.form.get("new_email", "").strip().lower()

        if not is_valid_email(new_email):
            flash("Please enter a valid email address.", "error")
        else:
            existing_user = get_user_by_email(new_email)
            if existing_user and existing_user["id"] != current_user["id"]:
                flash("That email address is already in use.", "error")
            else:
                conn = get_db()
                conn.execute(
                    "UPDATE users SET email = ? WHERE id = ?",
                    (new_email, current_user["id"]),
                )
                conn.commit()
                conn.close()

                flash("Email updated successfully.", "success")
                return redirect(url_for("user"))

    return render_template("update_email.html", user=current_user)


@app.route("/user/reset-password", methods=["GET", "POST"])
def reset_password():
    current_user = ensure_current_user()
    if current_user is None:
        flash("User not found.", "error")
        return redirect(url_for("index"))

    if request.method == "POST":
        current_password = request.form.get("current_password", "")
        new_password = request.form.get("new_password", "")
        confirm_password = request.form.get("confirm_password", "")

        if not check_password_hash(current_user["password_hash"], current_password):
            flash("Current password is incorrect.", "error")
        elif len(new_password) < 8:
            flash("New password must be at least 8 characters long.", "error")
        elif new_password != confirm_password:
            flash("New password and confirmation do not match.", "error")
        else:
            conn = get_db()
            conn.execute(
                "UPDATE users SET password_hash = ? WHERE id = ?",
                (generate_password_hash(new_password), current_user["id"]),
            )
            conn.commit()
            conn.close()

            flash("Password reset successfully.", "success")
            return redirect(url_for("user"))

    return render_template("reset_password.html", user=current_user)


if __name__ == "__main__":
    app.run()
