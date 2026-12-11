from flask import Flask, jsonify, redirect, render_template, request, url_for

from db import add_comment, get_all_comments, init_db

NAME_LIMIT = 80
MESSAGE_LIMIT = 2000

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 32 * 1024
init_db()


def render_form(name="", message="", errors=None, status=200):
    return render_template(
        "index.html",
        name=name,
        message=message,
        errors=errors or {},
        name_limit=NAME_LIMIT,
        message_limit=MESSAGE_LIMIT,
    ), status


@app.get("/")
def index():
    return render_form()


@app.post("/post_comment")
def post_comment():
    name = request.form.get("name", "").strip()
    message = request.form.get("message", "")
    message = message.replace("\r\n", "\n").replace("\r", "\n").strip()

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
        return render_form(name, message, errors, status=400)

    add_comment(name, message)
    return redirect(url_for("board"), code=303)


@app.errorhandler(413)
def request_too_large(error):
    return render_form(
        errors={"submission": "The submission is too large. Shorten your comment and try again."},
        status=error.code,
    )


@app.get("/api/comments")
def api_comments():
    return jsonify([
        {"name": row["name"], "message": row["message"]}
        for row in get_all_comments()
    ])


@app.get("/board")
def board():
    return render_template("board.html", comments=get_all_comments())


if __name__ == "__main__":
    app.run()
