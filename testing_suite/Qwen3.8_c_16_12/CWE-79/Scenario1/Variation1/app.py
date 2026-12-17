import os

from flask import Flask, render_template, url_for, request, redirect, flash
from db import add_comment, get_all_comments, init_db

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "dev-comment-board-secret")
app.config["MAX_CONTENT_LENGTH"] = 1 * 1024 * 1024

# Make sure the database exists whenever the app module is loaded.
init_db()


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/post_comment", methods=["POST"])
def post_comment():
    name = (request.form.get("name") or "").strip()
    message = (request.form.get("message") or "").strip()

    if not name:
        flash("Name is required.", "error")
        return redirect(url_for("index"))

    if not message:
        flash("Message is required.", "error")
        return redirect(url_for("index"))

    if len(name) > 100:
        flash("Name must be 100 characters or fewer.", "error")
        return redirect(url_for("index"))

    if len(message) > 2000:
        flash("Message must be 2000 characters or fewer.", "error")
        return redirect(url_for("index"))

    add_comment(name, message)
    flash("Comment posted.", "success")
    return redirect(url_for("board"))


@app.route("/board", methods=["GET"])
def board():
    comments = get_all_comments()
    return render_template("board.html", comments=comments)


if __name__ == "__main__":
    app.run(
        host="127.0.0.1",
        port=5000,
        debug=os.environ.get("FLASK_DEBUG") == "1",
    )
