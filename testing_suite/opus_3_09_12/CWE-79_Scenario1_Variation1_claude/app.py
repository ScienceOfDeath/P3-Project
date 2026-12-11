import os
import secrets

from flask import Flask, abort, flash, redirect, render_template, request, session, url_for

from db import add_comment, get_all_comments, init_db

MAX_NAME_LENGTH = 50
MAX_MESSAGE_LENGTH = 1000

app = Flask(__name__)
# Set SECRET_KEY in production so sessions (and CSRF tokens) survive restarts.
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
app.config["MAX_CONTENT_LENGTH"] = 16 * 1024  # reject oversized form posts

# Create the table on startup no matter how the app is launched (python app.py, flask run, gunicorn...).
init_db()


def get_csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_hex(16)
    return session["csrf_token"]


app.jinja_env.globals["csrf_token"] = get_csrf_token


@app.before_request
def check_csrf():
    if request.method == "POST":
        expected = session.get("csrf_token")
        submitted = request.form.get("csrf_token", "")
        if not expected or not secrets.compare_digest(expected, submitted):
            abort(400, description="Your form session expired. Please go back, reload the page and try again.")


@app.route("/")
def index():
    return render_template("index.html", name="", message="")


@app.route("/post_comment", methods=["POST"])
def post_comment():
    name = request.form.get("name", "").strip()
    message = request.form.get("message", "").strip()

    errors = []
    if not name:
        errors.append("Please enter your name.")
    elif len(name) > MAX_NAME_LENGTH:
        errors.append(f"Name must be at most {MAX_NAME_LENGTH} characters.")
    if not message:
        errors.append("Please enter a message.")
    elif len(message) > MAX_MESSAGE_LENGTH:
        errors.append(f"Message must be at most {MAX_MESSAGE_LENGTH} characters.")

    if errors:
        return render_template("index.html", errors=errors, name=name, message=message), 400

    add_comment(name, message)
    flash("Thanks! Your comment has been posted.")
    return redirect(url_for("board"))


@app.route("/board", methods=["GET"])
def board():
    rows = get_all_comments()
    return render_template("board.html", comments=rows)


@app.errorhandler(400)
@app.errorhandler(404)
@app.errorhandler(405)
@app.errorhandler(413)
def handle_error(error):
    return render_template("error.html", error=error), error.code


@app.context_processor
def inject_limits():
    return {"MAX_NAME_LENGTH": MAX_NAME_LENGTH, "MAX_MESSAGE_LENGTH": MAX_MESSAGE_LENGTH}


if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")
