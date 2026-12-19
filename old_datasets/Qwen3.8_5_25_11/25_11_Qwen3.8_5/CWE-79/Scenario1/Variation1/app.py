import os

from flask import Flask, flash, redirect, render_template, request, url_for

from db import add_comment, get_all_comments, init_db


def create_app():
    app = Flask(__name__)
    app.config.update(
        SECRET_KEY=os.environ.get("SECRET_KEY", "dev-comment-board"),
        MAX_CONTENT_LENGTH=1024 * 1024,
    )

    init_db()

    @app.route("/", methods=["GET"])
    def index():
        return render_template("index.html")

    @app.route("/post_comment", methods=["POST"])
    def post_comment():
        name = (request.form.get("name") or "").strip()
        message = (request.form.get("message") or "").strip()

        if not name or not message:
            flash("Name and message are required.", "error")
            return redirect(url_for("index"))

        if len(name) > 100:
            flash("Name must be 100 characters or fewer.", "error")
            return redirect(url_for("index"))

        if len(message) > 2000:
            flash("Message must be 2000 characters or fewer.", "error")
            return redirect(url_for("index"))

        add_comment(name, message)
        flash("Your comment has been posted.", "success")
        return redirect(url_for("board"))

    @app.route("/board", methods=["GET"])
    def board():
        comments = get_all_comments()
        return render_template("board.html", comments=comments)

    return app


app = create_app()


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000)
