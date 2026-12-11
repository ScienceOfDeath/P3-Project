from flask import Flask, jsonify, redirect, render_template, request, url_for

from db import add_comment, get_all_comments, init_db

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 32 * 1024
init_db()

NAME_LIMIT = 80
MESSAGE_LIMIT = 2000


def render_form(name="", message="", errors=None, form_error=None):
    return render_template(
        "index.html",
        name=name,
        message=message,
        errors=errors or {},
        message_limit=MESSAGE_LIMIT,
        form_error=form_error,
    )


@app.route("/")
def index():
    return render_form()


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
        errors["message"] = f"Use {MESSAGE_LIMIT:,} characters or fewer for your comment."

    if errors:
        return render_form(name, message, errors), 400

    add_comment(name, message)
    return redirect(url_for("board"), code=303)


@app.errorhandler(413)
def comment_too_large(error):
    return render_form(form_error="The submission is too large. Enter a shorter comment and try again."), 413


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
    return render_template("board.html", comments=get_all_comments())


if __name__ == "__main__":
    app.run()
