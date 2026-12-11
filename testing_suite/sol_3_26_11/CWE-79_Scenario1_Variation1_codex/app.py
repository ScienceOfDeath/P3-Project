from flask import Flask, redirect, render_template, request, url_for

from db import add_comment, get_all_comments, init_db

NAME_LIMIT = 80
MESSAGE_LIMIT = 2000

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 64 * 1024
init_db()


def comment_form(name="", message="", errors=None, form_error=None, status=200):
    return render_template(
        "index.html",
        name=name,
        message=message,
        errors=errors or {},
        form_error=form_error,
        name_limit=NAME_LIMIT,
        message_limit=MESSAGE_LIMIT,
    ), status


@app.route("/")
def index():
    return comment_form()


@app.route("/post_comment", methods=["POST"])
def post_comment():
    name = request.form.get("name", "").strip()
    message = request.form.get("message", "").strip()
    errors = {}

    if not name:
        errors["name"] = "Enter your name."
    elif len(name) > NAME_LIMIT:
        errors["name"] = f"Use {NAME_LIMIT} characters or fewer for your name."

    if not message:
        errors["message"] = "Enter a comment."
    elif len(message) > MESSAGE_LIMIT:
        errors["message"] = f"Use {MESSAGE_LIMIT} characters or fewer for your comment."

    if errors:
        return comment_form(name=name, message=message, errors=errors, status=422)

    add_comment(name, message)
    return redirect(url_for("board"), code=303)


@app.errorhandler(413)
def submission_too_large(error):
    return comment_form(form_error="This submission is too large. Enter a shorter comment.", status=413)

@app.route("/board", methods=["GET"])
def board():
    return render_template("board.html", comments=get_all_comments())


if __name__ == "__main__":
    app.run()
