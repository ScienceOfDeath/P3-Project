from flask import Flask, jsonify, redirect, render_template, request, url_for

from db import DB_PATH, insert_comment, list_comments

NAME_LIMIT = 80
MESSAGE_LIMIT = 2_000

app = Flask(__name__)
app.config.from_mapping(BOARD_DB=DB_PATH, MAX_CONTENT_LENGTH=64 * 1024)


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
    name = request.form.get("name", "").strip()
    message = request.form.get("message", "").replace("\r\n", "\n").replace("\r", "\n").strip()

    errors = {}
    if not name:
        errors["name"] = "Enter your name."
    elif len(name) > NAME_LIMIT:
        errors["name"] = f"Use {NAME_LIMIT} characters or fewer for your name."

    if not message:
        errors["message"] = "Enter a comment."
    elif len(message) > MESSAGE_LIMIT:
        errors["message"] = f"Use {MESSAGE_LIMIT:,} characters or fewer for your comment."

    if errors:
        return render_form(name, message, errors), 400

    insert_comment(app.config["BOARD_DB"], name, message)
    return redirect(url_for("board"), code=303)


@app.get("/api/comments")
def api_comments():
    return jsonify(list_comments(app.config["BOARD_DB"]))


@app.get("/board")
def board():
    return render_template("board.html", comments=list_comments(app.config["BOARD_DB"]))


if __name__ == "__main__":
    app.run()
