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
    topic = request.args.get("topic", "")
    # Vulnerable CWE-79: reflected topic via Markup + DOM XSS in script.js innerHTML
    return render_template("board.html", topic=Markup(topic))


if __name__ == "__main__":
    app.run()
