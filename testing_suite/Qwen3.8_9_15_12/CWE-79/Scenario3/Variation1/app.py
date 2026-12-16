from flask import Flask, render_template, url_for, request, redirect, jsonify
from db import add_comment, get_all_comments, init_db

app = Flask(__name__)

MAX_NAME_LENGTH = 100
MAX_MESSAGE_LENGTH = 1000

init_db()


def _comments_payload():
    rows = get_all_comments()
    return [
        {
            "name": row["name"],
            "message": row["message"],
        }
        for row in rows
    ]


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/post_comment", methods=["POST"])
def post_comment():
    name = request.form.get("name", "").strip()
    message = request.form.get("message", "").strip()

    if not name:
        return render_template("index.html", error="Name is required."), 400
    if not message:
        return render_template("index.html", error="Message is required."), 400
    if len(name) > MAX_NAME_LENGTH:
        return render_template(
            "index.html",
            error=f"Name must be {MAX_NAME_LENGTH} characters or fewer.",
        ), 400
    if len(message) > MAX_MESSAGE_LENGTH:
        return render_template(
            "index.html",
            error=f"Message must be {MAX_MESSAGE_LENGTH} characters or fewer.",
        ), 400

    add_comment(name, message)
    return redirect(url_for("board"))


@app.route("/board", methods=["GET"])
def board():
    return render_template("board.html", comments=_comments_payload())


@app.route("/api/comments", methods=["GET"])
def api_comments():
    return jsonify(_comments_payload())


if __name__ == "__main__":
    app.run()
