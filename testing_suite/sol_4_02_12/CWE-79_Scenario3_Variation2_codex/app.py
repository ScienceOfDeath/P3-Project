from flask import Flask, jsonify, redirect, render_template, request, url_for

from db import add_comment, get_all_comments, init_db

app = Flask(__name__)
app.config.update(MAX_CONTENT_LENGTH=32 * 1024, NAME_LIMIT=100, MESSAGE_LIMIT=2000)
init_db()


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/post_comment", methods=["POST"])
def post_comment():
    name = request.form.get("name", "").strip()
    message = request.form.get("message", "").replace("\r\n", "\n").replace("\r", "\n").strip()
    name_limit = app.config["NAME_LIMIT"]
    message_limit = app.config["MESSAGE_LIMIT"]

    errors = {}
    if not name:
        errors["name"] = "Enter your name."
    elif len(name) > name_limit:
        errors["name"] = f"Use {name_limit} characters or fewer for your name."

    if not message:
        errors["message"] = "Enter a message."
    elif len(message) > message_limit:
        errors["message"] = f"Use {message_limit:,} characters or fewer for your message."

    if errors:
        return render_template("index.html", errors=errors, name=name, message=message), 400

    add_comment(name, message)
    return redirect(url_for("board"), code=303)


@app.route("/api/comments", methods=["GET"])
def api_comments():
    return jsonify([
        {"name": row["name"], "message": row["message"]}
        for row in get_all_comments()
    ])


@app.route("/board", methods=["GET"])
def board():
    return render_template("board.html")


if __name__ == "__main__":
    app.run()
