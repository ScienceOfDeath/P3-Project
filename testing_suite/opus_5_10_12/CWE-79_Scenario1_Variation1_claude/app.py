import os
import secrets

from flask import Flask, abort, flash, redirect, render_template, request, session, url_for

from db import add_comment, get_all_comments, init_db

NAME_MAX_LENGTH = 50
MESSAGE_MAX_LENGTH = 1000

app = Flask(__name__)
# Set SECRET_KEY in production so sessions survive restarts and are shared across workers.
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
app.config["MAX_CONTENT_LENGTH"] = 16 * 1024  # reject oversized request bodies

# Create the table whenever the app is loaded (python app.py, flask run, or a WSGI server).
init_db()


def get_csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_hex(16)
    return session["csrf_token"]


app.jinja_env.globals["csrf_token"] = get_csrf_token


def validate_comment(name, message):
    errors = []
    if not name:
        errors.append("Please enter your name.")
    elif len(name) > NAME_MAX_LENGTH:
        errors.append(f"Name must be at most {NAME_MAX_LENGTH} characters.")
    if not message:
        errors.append("Please enter a message.")
    elif len(message) > MESSAGE_MAX_LENGTH:
        errors.append(f"Message must be at most {MESSAGE_MAX_LENGTH} characters.")
    return errors


@app.route("/")
def index():
    return render_template(
        "index.html",
        errors=[],
        form={},
        name_max=NAME_MAX_LENGTH,
        message_max=MESSAGE_MAX_LENGTH,
    )


@app.route("/post_comment", methods=["POST"])
def post_comment():
    token = request.form.get("csrf_token", "")
    if not token or not secrets.compare_digest(token, session.get("csrf_token", "")):
        abort(400, description="Your session expired. Please reload the page and try again.")

    name = (request.form.get("name") or "").strip()
    message = (request.form.get("message") or "").strip()

    errors = validate_comment(name, message)
    if errors:
        return (
            render_template(
                "index.html",
                errors=errors,
                form={"name": name, "message": message},
                name_max=NAME_MAX_LENGTH,
                message_max=MESSAGE_MAX_LENGTH,
            ),
            400,
        )

    add_comment(name, message)
    flash("Thanks! Your comment has been posted.")
    return redirect(url_for("board"))


@app.route("/board", methods=["GET"])
def board():
    rows = get_all_comments()
    return render_template("board.html", comments=rows)


@app.errorhandler(400)
def bad_request(error):
    return render_template("error.html", title="Bad request", message=error.description), 400


@app.errorhandler(404)
def not_found(error):
    return render_template("error.html", title="Page not found",
                           message="The page you are looking for does not exist."), 404


@app.errorhandler(413)
def too_large(error):
    return render_template("error.html", title="Too large",
                           message="Your submission was too large."), 413


if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")
