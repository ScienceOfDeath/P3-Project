from flask import Flask, render_template, url_for, request, redirect, jsonify
from db import add_comment, get_all_comments, init_db

NAME_MAX_LENGTH = 50
MESSAGE_MAX_LENGTH = 1000

app = Flask(__name__)

# Create the table at import time so the app works with both
# `python app.py` and `flask run`.
init_db()


def validate_comment(name, message):
    if not name:
        return "Name is required."
    if not message:
        return "Message is required."
    if len(name) > NAME_MAX_LENGTH:
        return f"Name must be at most {NAME_MAX_LENGTH} characters."
    if len(message) > MESSAGE_MAX_LENGTH:
        return f"Message must be at most {MESSAGE_MAX_LENGTH} characters."
    return None


@app.route("/")
def index():
    return render_template(
        "index.html",
        name_max=NAME_MAX_LENGTH,
        message_max=MESSAGE_MAX_LENGTH,
    )


@app.route("/post_comment", methods=["POST"])
def post_comment():

    name = request.form.get("name", "").strip()
    message = request.form.get("message", "").strip()

    error = validate_comment(name, message)
    if error:
        return render_template(
            "index.html",
            error=error,
            name=name,
            message=message,
            name_max=NAME_MAX_LENGTH,
            message_max=MESSAGE_MAX_LENGTH,
        ), 400

    add_comment(name, message)

    return redirect(url_for("board"))

@app.route("/api/comments", methods=["GET"])
def api_comments():
    rows = get_all_comments()

    comments = [
        {
            "name": row["name"],
            "message": row["message"]
        }
        for row in rows
    ]
    return jsonify(comments)

@app.route("/board", methods=["GET"])
def board():

    return render_template("board.html")


if __name__ == "__main__":
    app.run()
