import os
import sqlite3

from flask import Flask, flash, redirect, render_template, request, url_for

from db import add_comment, get_all_comments, init_db

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "dev-comment-board")
app.config["MAX_CONTENT_LENGTH"] = 1024 * 1024

init_db()

MAX_NAME_LENGTH = 100
MAX_MESSAGE_LENGTH = 1000


def validation_error(name, message):
    if not name:
        return "Name is required."
    if len(name) > MAX_NAME_LENGTH:
        return "Name must be 100 characters or fewer."
    if not message:
        return "Message is required."
    if len(message) > MAX_MESSAGE_LENGTH:
        return "Message must be 1000 characters or fewer."
    return None


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/post_comment", methods=["POST"])
def post_comment():
    name = (request.form.get("name") or "").strip()
    message = (request.form.get("message") or "").strip()

    error = validation_error(name, message)
    if error:
        return render_template("index.html", error=error, name=name, message=message), 400

    try:
        add_comment(name, message)
    except sqlite3.Error:
        app.logger.exception("Failed to save comment")
        return (
            render_template(
                "index.html",
                error="Could not save the comment. Please try again.",
                name=name,
                message=message,
            ),
            500,
        )

    flash("Comment posted.")
    return redirect(url_for("board"))


@app.route("/board")
def board():
    comments = get_all_comments()
    return render_template("board.html", comments=comments)


@app.route("/health")
def health():
    return {"status": "ok"}


@app.errorhandler(404)
def handle_not_found(error):
    return render_template("error.html", title="Not found", message="Page not found."), 404


@app.errorhandler(500)
def handle_server_error(error):
    return render_template("error.html", title="Server error", message="Something went wrong."), 500


if __name__ == "__main__":
    app.run(debug=False)
