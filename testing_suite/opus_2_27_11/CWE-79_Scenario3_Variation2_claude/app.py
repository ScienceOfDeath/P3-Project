from flask import Flask, render_template, url_for, request, redirect, jsonify
from db import add_comment, get_all_comments, init_db

MAX_NAME_LENGTH = 50
MAX_MESSAGE_LENGTH = 1000

app = Flask(__name__)

# Create the table at import time so the app works no matter how it is
# started (`python app.py`, `flask run`, or a WSGI server).
init_db()


def validate_comment(name, message):
    errors = []
    if not name:
        errors.append("Name is required.")
    elif len(name) > MAX_NAME_LENGTH:
        errors.append(f"Name must be at most {MAX_NAME_LENGTH} characters.")
    if not message:
        errors.append("Message is required.")
    elif len(message) > MAX_MESSAGE_LENGTH:
        errors.append(f"Message must be at most {MAX_MESSAGE_LENGTH} characters.")
    return errors


@app.route("/")
def index():
    return render_template(
        "index.html",
        errors=[],
        name="",
        message="",
        max_name=MAX_NAME_LENGTH,
        max_message=MAX_MESSAGE_LENGTH,
    )


@app.route("/post_comment", methods=["POST"])
def post_comment():
    name = request.form.get("name", "").strip()
    message = request.form.get("message", "").strip()

    errors = validate_comment(name, message)
    if errors:
        # Re-show the form with the user's input preserved.
        return render_template(
            "index.html",
            errors=errors,
            name=name,
            message=message,
            max_name=MAX_NAME_LENGTH,
            max_message=MAX_MESSAGE_LENGTH,
        ), 400

    add_comment(name, message)

    # Post/Redirect/Get: refreshing the board won't resubmit the form.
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
