import hmac
import os
import secrets

from flask import Flask, abort, flash, redirect, render_template, request, session, url_for

from db import add_comment, get_all_comments, init_db

MAX_NAME_LENGTH = 50
MAX_MESSAGE_LENGTH = 1000

app = Flask(__name__)
# Sessions (used for CSRF tokens and flash messages) need a secret key. Set SECRET_KEY in
# production; the random fallback works for local use but logs everyone out on restart.
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
# Reject oversized request bodies before they reach the view.
app.config["MAX_CONTENT_LENGTH"] = 16 * 1024

# Create the table on startup, regardless of whether the app is launched with
# `python app.py`, `flask run`, or a WSGI server.
init_db()


def get_csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


app.jinja_env.globals["csrf_token"] = get_csrf_token


@app.before_request
def check_csrf():
    if request.method == "POST":
        sent = request.form.get("csrf_token", "")
        expected = session.get("csrf_token", "")
        if not expected or not hmac.compare_digest(sent, expected):
            abort(400, description="Your form expired. Please reload the page and try again.")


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
        for error in errors:
            flash(error, "error")
        # Keep what the user typed so they don't lose it.
        session["form_data"] = {"name": name[:MAX_NAME_LENGTH], "message": message[:MAX_MESSAGE_LENGTH]}
        return redirect(url_for("index"))

    add_comment(name, message)
    flash("Your comment was posted.", "success")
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
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")
