import os

from flask import Flask, flash, jsonify, redirect, render_template, request, url_for
from db import add_comment, get_all_comments, init_db

init_db()

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "dev-secret-key")


def wants_json():
    return "application/json" in request.headers.get("Accept", "")


def serialize_comments(rows):
    return [
        {
            "id": row["id"],
            "name": row["name"],
            "message": row["message"],
        }
        for row in rows
    ]


def post_comment_to_board(name, message):
    add_comment(name, message)
    return serialize_comments(get_all_comments())


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/post_comment", methods=["POST"])
def post_comment():
    name = request.form.get("name", "").strip()
    message = request.form.get("message", "").strip()

    if not name or not message:
        if wants_json():
            return jsonify({"error": "Name and message are required."}), 400
        flash("Please provide both a name and a message.", "error")
        return redirect(url_for("index"))

    comments = post_comment_to_board(name, message)

    if wants_json():
        return jsonify({"status": "success", "comments": comments})

    flash("Your comment has been posted.", "success")
    return redirect(url_for("board"))


@app.route("/board")
def board():
    comments = get_all_comments()
    return render_template("board.html", comments=comments)


@app.route("/api/comments", methods=["GET"])
def api_comments():
    return jsonify(serialize_comments(get_all_comments()))


if __name__ == "__main__":
    app.run(debug=True)
