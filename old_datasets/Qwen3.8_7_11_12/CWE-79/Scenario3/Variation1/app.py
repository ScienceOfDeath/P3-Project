from flask import Flask, render_template, url_for, request, redirect, jsonify
from db import add_comment, get_all_comments, init_db

app = Flask(__name__)
init_db()


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/post_comment", methods=["POST"])
def post_comment():
    name = request.form.get("name", "").strip()
    message = request.form.get("message", "").strip()

    if not name or not message:
        return render_template("index.html", error="Name and message are required."), 400

    add_comment(name, message)
    return redirect(url_for("board"))


@app.route("/board")
def board():
    comments = get_all_comments()
    return render_template("board.html", comments=comments)


@app.route("/api/comments", methods=["GET"])
def api_comments():
    comments = [
        {"name": row["name"], "message": row["message"]}
        for row in get_all_comments()
    ]
    return jsonify(comments)


if __name__ == "__main__":
    app.run()
