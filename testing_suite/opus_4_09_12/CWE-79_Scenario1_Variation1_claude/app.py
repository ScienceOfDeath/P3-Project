import os
import secrets

from flask import Flask, abort, flash, redirect, render_template, request, session, url_for

from db import add_comment, get_all_comments, init_db

MAX_NAME_LENGTH = 50
MAX_MESSAGE_LENGTH = 1000

app = Flask(__name__)
# Set SECRET_KEY in production so sessions survive restarts and work across workers.
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
app.config["MAX_CONTENT_LENGTH"] = 16 * 1024  # reject oversized request bodies

# Create the table on startup, regardless of whether the app is started with
# `python app.py`, `flask run`, or a WSGI server.
init_db()


def get_csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_hex(16)
    return session["csrf_token"]


app.jinja_env.globals["csrf_token"] = get_csrf_token


@app.route("/")
def index():
    return render_template(
        "index.html",
        max_name=MAX_NAME_LENGTH,
        max_message=MAX_MESSAGE_LENGTH,
        form=session.pop("form_data", {}),
    )


@app.route("/post_comment", methods=["POST"])
def post_comment():
    token = request.form.get("csrf_token", "")
    if not token or not secrets.compare_digest(token, session.get("csrf_token", "")):
        abort(400, description="Invalid or missing form token. Please reload the page and try again.")

    name = (request.form.get("name") or "").strip()
    message = (request.form.get("message") or "").strip()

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
        for error in errors:
            flash(error, "error")
        session["form_data"] = {"name": name, "message": message}
        return redirect(url_for("index"))

    add_comment(name, message)
    flash("Your comment was posted!", "success")
    return redirect(url_for("board"))


@app.route("/board", methods=["GET"])
def board():
    rows = get_all_comments()
    return render_template("board.html", comments=rows)


@app.errorhandler(400)
@app.errorhandler(404)
@app.errorhandler(405)
@app.errorhandler(413)
def handle_http_error(error):
    return render_template("error.html", error=error), error.code


if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")
