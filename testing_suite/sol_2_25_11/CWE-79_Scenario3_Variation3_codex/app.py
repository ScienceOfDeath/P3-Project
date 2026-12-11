from flask import Flask, jsonify, redirect, render_template, request, url_for

from db import DB_PATH, add_comment, list_comments

app = Flask(__name__)
app.config.from_mapping(BOARD_DB=DB_PATH, MAX_CONTENT_LENGTH=64 * 1024)

NAME_LIMIT = 80
MESSAGE_LIMIT = 2000


def render_form(name="", message="", error=None):
    return render_template(
        "index.html",
        name=name,
        message=message,
        error=error,
        name_limit=NAME_LIMIT,
        message_limit=MESSAGE_LIMIT,
    )


@app.get("/")
def index():
    return render_form()


@app.post("/post_comment")
def post_comment():
    name = request.form.get("name", "").strip()
    message = request.form.get("message", "").strip()

    if not name or not message:
        return render_form(name, message, "Enter both a name and a comment."), 400
    if len(name) > NAME_LIMIT or len(message) > MESSAGE_LIMIT:
        error = f"Use up to {NAME_LIMIT} characters for your name and {MESSAGE_LIMIT} for your comment."
        return render_form(name, message, error), 400

    add_comment(app.config["BOARD_DB"], name, message)
    return redirect(url_for("board"), code=303)


@app.get("/api/comments")
def api_comments():
    return jsonify(list_comments(app.config["BOARD_DB"]))


@app.get("/board")
def board():
    return render_template("board.html", comments=list_comments(app.config["BOARD_DB"]))


if __name__ == "__main__":
    app.run()
