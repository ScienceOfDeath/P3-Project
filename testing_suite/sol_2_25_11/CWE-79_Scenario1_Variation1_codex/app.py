from flask import Flask, redirect, render_template, request, url_for

from db import add_comment, get_all_comments, init_db

NAME_LIMIT = 80
MESSAGE_LIMIT = 2000

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 64 * 1024
init_db()


def render_form(name="", message="", error=None):
    return render_template(
        "index.html",
        name=name,
        message=message,
        error=error,
        name_limit=NAME_LIMIT,
        message_limit=MESSAGE_LIMIT,
    )


@app.route("/")
def index():
    return render_form()


@app.route("/post_comment", methods=["POST"])
def post_comment():
    name = request.form.get("name", "").strip()
    message = request.form.get("message", "").replace("\r\n", "\n").replace("\r", "\n").strip()

    if not name or not message:
        return render_form(name, message, "Enter your name and a comment."), 400
    if len(name) > NAME_LIMIT or len(message) > MESSAGE_LIMIT:
        error = f"Use up to {NAME_LIMIT} characters for your name and {MESSAGE_LIMIT} for your comment."
        return render_form(name, message, error), 400

    add_comment(name, message)

    return redirect(url_for("board"), code=303)


@app.errorhandler(413)
def submission_too_large(_error):
    return render_form(error="Your submission is too large. Shorten your comment and try again."), 413


@app.get("/board")
def board():

    rows = get_all_comments()

    return render_template("board.html", comments=rows)


if __name__ == "__main__":
    app.run()
