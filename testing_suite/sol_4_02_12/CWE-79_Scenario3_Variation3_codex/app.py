from flask import Flask, jsonify, redirect, render_template, request, url_for

from db import get_comments, init_db, insert_comment

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 64 * 1024
init_db()

NAME_LIMIT = 80
MESSAGE_LIMIT = 2000


def render_form(name="", message="", errors=None):
    return render_template(
        "index.html",
        name=name,
        message=message,
        errors=errors or {},
        name_limit=NAME_LIMIT,
        message_limit=MESSAGE_LIMIT,
    )


@app.get("/")
def index():
    return render_form()


@app.post("/post_comment")
def post_comment():
    name = request.form.get("name", "")
    message = request.form.get("message", "").replace("\r\n", "\n").replace("\r", "\n")
    clean_name = name.strip()
    clean_message = message.strip()
    errors = {}

    if not clean_name:
        errors["name"] = "Enter your name."
    elif len(clean_name) > NAME_LIMIT:
        errors["name"] = f"Use {NAME_LIMIT} characters or fewer for your name."

    if not clean_message:
        errors["message"] = "Enter a comment."
    elif len(clean_message) > MESSAGE_LIMIT:
        errors["message"] = f"Use {MESSAGE_LIMIT} characters or fewer for your comment."

    if errors:
        return render_form(name, message, errors), 400

    insert_comment(clean_name, clean_message)
    return redirect(url_for("board"), code=303)


@app.get("/api/comments")
def api_comments():
    return jsonify([dict(comment) for comment in get_comments()])


@app.get("/board")
def board():
    return render_template("board.html", comments=get_comments())


if __name__ == "__main__":
    app.run()
