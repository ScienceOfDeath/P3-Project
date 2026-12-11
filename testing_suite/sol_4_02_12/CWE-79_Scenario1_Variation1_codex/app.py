from flask import Flask, redirect, render_template, request, url_for

from db import add_comment, get_all_comments, init_db

NAME_LIMIT = 80
MESSAGE_LIMIT = 2000

app = Flask(__name__)
init_db()


@app.route("/")
def index():
    return render_template(
        "index.html", name_limit=NAME_LIMIT, message_limit=MESSAGE_LIMIT
    )


@app.route("/post_comment", methods=["POST"])
def post_comment():

    name = request.form.get("name", "").strip()
    message = (
        request.form.get("message", "").replace("\r\n", "\n").replace("\r", "\n").strip()
    )
    errors = {}
    if not name or len(name) > NAME_LIMIT:
        errors["name"] = f"Enter a name between 1 and {NAME_LIMIT} characters."
    if not message or len(message) > MESSAGE_LIMIT:
        errors["message"] = f"Enter a comment between 1 and {MESSAGE_LIMIT} characters."

    if errors:
        return render_template(
            "index.html",
            name=name,
            message=message,
            errors=errors,
            name_limit=NAME_LIMIT,
            message_limit=MESSAGE_LIMIT,
        ), 400

    add_comment(name, message)

    return redirect(url_for("board"), code=303)

@app.route("/board", methods=["GET"])
def board():

    rows = get_all_comments()

    return render_template("board.html", comments=rows)


if __name__ == "__main__":
    app.run()
