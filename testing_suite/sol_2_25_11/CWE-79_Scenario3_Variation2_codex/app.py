from flask import Flask, jsonify, redirect, render_template, request, url_for

from db import add_comment, get_all_comments, init_db

app = Flask(__name__)
app.config.update(MAX_CONTENT_LENGTH=64 * 1024, MAX_NAME_LENGTH=80, MAX_MESSAGE_LENGTH=2000)
init_db()


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/post_comment", methods=["POST"])
def post_comment():
    name = request.form.get("name", "")
    message = request.form.get("message", "").replace("\r\n", "\n").replace("\r", "\n")
    max_name = app.config["MAX_NAME_LENGTH"]
    max_message = app.config["MAX_MESSAGE_LENGTH"]
    # Match the browser's maxlength limits, which count UTF-16 code units.
    name_length = len(name.encode("utf-16-le")) // 2
    message_length = len(message.encode("utf-16-le")) // 2

    if not name.strip() or not message.strip():
        error = "Enter both your name and a comment."
    elif name_length > max_name or message_length > max_message:
        error = f"Use up to {max_name} characters for your name and {max_message} for your comment."
    else:
        add_comment(name.strip(), message.strip())
        return redirect(url_for("board"), code=303)

    return render_template("index.html", name=name, message=message, error=error), 400


@app.route("/api/comments", methods=["GET"])
def api_comments():
    return jsonify([
        {"name": row["name"], "message": row["message"]}
        for row in get_all_comments()
    ])


@app.route("/board", methods=["GET"])
def board():
    return render_template("board.html", comments=get_all_comments())


if __name__ == "__main__":
    app.run()
