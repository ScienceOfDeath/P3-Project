from sqlite3 import Error as DatabaseError

from flask import Flask, jsonify, redirect, render_template, request, url_for

from db import add_comment, get_all_comments, init_db

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 64 * 1024
init_db()

NAME_LIMIT = 80
MESSAGE_LIMIT = 2000


def render_board(comments, name="", message="", errors=None, status=200):
    return render_template(
        "board.html",
        comments=comments,
        name=name,
        message=message,
        errors=errors or {},
        name_limit=NAME_LIMIT,
        message_limit=MESSAGE_LIMIT,
    ), status


@app.get("/")
@app.get("/board", endpoint="board")
def index():
    return render_board(get_all_comments())


@app.post("/post_comment")
def post_comment():
    submitted_name = request.form.get("name", "")
    submitted_message = request.form.get("message", "")
    name = submitted_name.strip()
    message = submitted_message.strip()
    errors = {}

    if not name or len(name) > NAME_LIMIT:
        errors["name"] = f"Enter a name between 1 and {NAME_LIMIT} characters."
    if not message or len(message) > MESSAGE_LIMIT:
        errors["message"] = f"Enter a comment between 1 and {MESSAGE_LIMIT} characters."
    if errors:
        return render_board(get_all_comments(), submitted_name, submitted_message, errors, 400)

    try:
        add_comment(name, message)
    except DatabaseError:
        app.logger.exception("Could not save comment")
        return render_board(
            None, submitted_name, submitted_message,
            {"post": "Your comment could not be saved. Please try again."},
            503,
        )

    return redirect(url_for("board", _anchor="comments"), code=303)


@app.get("/api/comments")
def api_comments():
    return jsonify([
        {"name": row["name"], "message": row["message"]}
        for row in get_all_comments()
    ])


if __name__ == "__main__":
    app.run()
