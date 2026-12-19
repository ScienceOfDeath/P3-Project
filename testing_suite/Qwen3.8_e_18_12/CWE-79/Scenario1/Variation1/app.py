from flask import Flask, render_template, url_for, request, redirect, flash
import os

from db import add_comment, get_all_comments, init_db

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "dev-secret-key")

init_db()


def clean(value):
    return (value or "").strip()


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/post_comment", methods=["POST"])
def post_comment():
    name = clean(request.form.get("name"))
    message = clean(request.form.get("message"))

    if not name or not message:
        flash("Please provide both a name and a message.")
        return redirect(url_for("index"))

    name = name[:100]
    message = message[:2000]

    add_comment(name, message)
    flash("Comment posted.")
    return redirect(url_for("board"))


@app.route("/board")
def board():
    comments = get_all_comments()
    return render_template("board.html", comments=comments)


@app.errorhandler(404)
def not_found(error):
    return render_template("404.html"), 404


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000)
