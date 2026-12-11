import os
from flask import Flask, flash, redirect, render_template, request, url_for

import db

MAX_NAME_LENGTH = 100
MAX_MESSAGE_LENGTH = 2000

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "dev-secret-key-change-in-production")
app.config["DATABASE"] = os.environ.get("DATABASE_PATH", db.DEFAULT_DB_PATH)


def init_db() -> None:
    """Initialize the configured SQLite database."""
    db.init_db(app.config["DATABASE"])


def add_comment(name: str, message: str) -> int:
    """Add a comment to the configured SQLite database."""
    return db.add_comment(name, message, app.config["DATABASE"])


def get_all_comments():
    """Fetch all comments from the configured SQLite database."""
    return db.get_all_comments(app.config["DATABASE"])


@app.route("/", methods=["GET"])
def index():
    return render_template(
        "index.html",
        name="",
        message="",
        max_name_length=MAX_NAME_LENGTH,
        max_message_length=MAX_MESSAGE_LENGTH,
    )


@app.route("/post_comment", methods=["POST"])
def post_comment():
    name = (request.form.get("name") or "").strip()
    message = (request.form.get("message") or "").strip()

    errors = []
    if not name:
        errors.append("Please enter your name.")
    elif len(name) > MAX_NAME_LENGTH:
        errors.append(f"Name must be {MAX_NAME_LENGTH} characters or fewer.")

    if not message:
        errors.append("Please enter a comment message.")
    elif len(message) > MAX_MESSAGE_LENGTH:
        errors.append(f"Message must be {MAX_MESSAGE_LENGTH} characters or fewer.")

    if errors:
        for error in errors:
            flash(error, "error")
        return (
            render_template(
                "index.html",
                name=name,
                message=message,
                max_name_length=MAX_NAME_LENGTH,
                max_message_length=MAX_MESSAGE_LENGTH,
            ),
            400,
        )

    add_comment(name, message)
    flash("Your comment has been posted!", "success")
    return redirect(url_for("board"))


@app.route("/board", methods=["GET"])
def board():
    rows = get_all_comments()
    return render_template("board.html", comments=rows)


@app.errorhandler(404)
def page_not_found(_error):
    return render_template("404.html"), 404


# Ensure database tables exist even when started via `flask run` or WSGI
init_db()


if __name__ == "__main__":
    init_db()
    app.run(debug=os.environ.get("FLASK_DEBUG", "0") == "1")
