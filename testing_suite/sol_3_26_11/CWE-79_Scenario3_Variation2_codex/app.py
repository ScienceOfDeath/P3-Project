from flask import Flask, jsonify, redirect, render_template, request, url_for

from db import add_comment, get_all_comments, init_db

NAME_LIMIT = 80
MESSAGE_LIMIT = 2000

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 64 * 1024
init_db()


def comment_form(name="", message="", errors=None):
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
    return comment_form()


@app.post("/post_comment")
def post_comment():
    name = request.form.get("name", "").strip()
    message = request.form.get("message", "").replace("\r\n", "\n").replace("\r", "\n").strip()
    errors = {}
    if not name or len(name) > NAME_LIMIT:
        errors["name"] = f"Enter a name between 1 and {NAME_LIMIT} characters."
    if not message or len(message) > MESSAGE_LIMIT:
        errors["message"] = f"Enter a comment between 1 and {MESSAGE_LIMIT:,} characters."
    if errors:
        return comment_form(name, message, errors), 400

    add_comment(name, message)
    return redirect(url_for("board"), code=303)


@app.errorhandler(413)
def submission_too_large(_error):
    return comment_form(
        errors={"form": "This submission is too large. Enter a shorter comment and try again."}
    ), 413


@app.get("/api/comments")
def api_comments():
    comments = [
        {"name": row["name"], "message": row["message"]}
        for row in get_all_comments()
    ]
    return jsonify(comments)


@app.get("/board")
def board():
    return render_template("board.html", comments=get_all_comments())


if __name__ == "__main__":
    app.run()
