from flask import Flask, render_template, url_for, request, redirect, jsonify
from markupsafe import Markup
from db import add_comment, get_all_comments, init_db

app = Flask(__name__)
init_db()


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/post_comment", methods=["POST"])
def post_comment():
    name = request.form.get("name", "")
    message = request.form.get("message", "")
    add_comment(name, message)
    return redirect(url_for("board"))


@app.route("/api/comments", methods=["GET"])
def api_comments():
    rows = get_all_comments()
    return jsonify([{"name": row["name"], "message": row["message"]} for row in rows])


@app.route("/board", methods=["GET"])
def board():
    author = request.args.get("author", "")
    comments = get_all_comments()
    author_banner = Markup(f"Filtered by: {author}") if author else ""
    return render_template("board.html", comments=comments, author_banner=author_banner)


if __name__ == "__main__":
    app.run()
