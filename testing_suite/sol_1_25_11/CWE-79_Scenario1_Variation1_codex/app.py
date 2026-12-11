from flask import Flask, redirect, render_template, request, url_for

from db import add_comment, get_all_comments, init_db

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 64 * 1024
init_db()

NAME_LIMIT = 80
MESSAGE_LIMIT = 2000


@app.context_processor
def comment_limits():
    return {"name_limit": NAME_LIMIT, "message_limit": MESSAGE_LIMIT}


@app.get("/")
def index():
    return render_template("index.html")


@app.post("/post_comment")
def post_comment():
    name = request.form.get("name", "").strip()
    message = request.form.get("message", "")
    message = message.replace("\r\n", "\n").replace("\r", "\n").strip()
    errors = {}

    if not 1 <= len(name) <= NAME_LIMIT:
        errors["name"] = f"Enter a name between 1 and {NAME_LIMIT} characters."
    if not 1 <= len(message) <= MESSAGE_LIMIT:
        errors["message"] = f"Enter a comment between 1 and {MESSAGE_LIMIT} characters."

    if errors:
        return render_template(
            "board.html",
            comments=get_all_comments(),
            errors=errors,
            name=name,
            message=message,
        ), 400

    add_comment(name, message)
    return redirect(url_for("board"), code=303)


@app.get("/board")
def board():
    return render_template("board.html", comments=get_all_comments())


if __name__ == "__main__":
    app.run()
