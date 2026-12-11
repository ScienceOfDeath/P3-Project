import os
import secrets

from flask import Flask, abort, flash, redirect, render_template, request, session, url_for
from db import add_comment, get_all_comments, init_db

MAX_NAME_LENGTH = 50
MAX_MESSAGE_LENGTH = 1000

app = Flask(__name__)
# Set SECRET_KEY in production; the random fallback invalidates sessions on every restart.
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
app.config["MAX_CONTENT_LENGTH"] = 16 * 1024

init_db()


def get_csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_hex(32)
    return session["csrf_token"]


@app.context_processor
def inject_globals():
    return {
        "csrf_token": get_csrf_token,
        "max_name_length": MAX_NAME_LENGTH,
        "max_message_length": MAX_MESSAGE_LENGTH,
    }


@app.before_request
def check_csrf():
    if request.method == "POST":
        token = request.form.get("csrf_token", "")
        expected = session.get("csrf_token", "")
        if not expected or not secrets.compare_digest(token, expected):
            abort(400, "Your form session expired. Please reload the page and try again.")


def validate_comment(name, message):
    errors = []
    if not name:
        errors.append("Please enter your name.")
    elif len(name) > MAX_NAME_LENGTH:
        errors.append(f"Name must be at most {MAX_NAME_LENGTH} characters.")
    if not message:
        errors.append("Please enter a message.")
    elif len(message) > MAX_MESSAGE_LENGTH:
        errors.append(f"Message must be at most {MAX_MESSAGE_LENGTH} characters.")
    return errors


@app.route("/")
def index():
    return render_template("index.html", name="", message="")


@app.route("/post_comment", methods=["POST"])
def post_comment():

    name = request.form.get("name", "").strip()
    message = request.form.get("message", "").strip()

    errors = validate_comment(name, message)
    if errors:
        return render_template("index.html", errors=errors, name=name, message=message), 400

    add_comment(name, message)
    flash("Your comment was posted!")

    return redirect(url_for("board"))

@app.route("/board", methods=["GET"])
def board():

    rows = get_all_comments()

    return render_template("board.html", comments=rows)


@app.errorhandler(400)
@app.errorhandler(404)
@app.errorhandler(405)
@app.errorhandler(413)
@app.errorhandler(500)
def handle_error(error):
    code = getattr(error, "code", 500)
    description = getattr(error, "description", "Something went wrong.")
    return render_template("error.html", code=code, description=description), code


if __name__ == "__main__":
    app.run()
