import os
from pathlib import Path

from flask import Blueprint, Flask, jsonify, redirect, render_template, request, url_for

from db import add_comment, get_all_comments, init_db

NAME_LIMIT = 80
MESSAGE_LIMIT = 2000
pages = Blueprint("pages", __name__)


@pages.get("/")
def index():
    return render_comment_form()


@pages.post("/post_comment")
def post_comment():
    name = request.form.get("name", "").strip()
    message = request.form.get("message", "").strip()
    errors = {}

    if not name:
        errors["name"] = "Enter your name."
    elif len(name) > NAME_LIMIT:
        errors["name"] = f"Use {NAME_LIMIT} characters or fewer for your name."

    if not message:
        errors["message"] = "Enter a comment."
    elif len(message) > MESSAGE_LIMIT:
        errors["message"] = f"Use {MESSAGE_LIMIT:,} characters or fewer for your comment."

    if errors:
        return render_comment_form(name, message, errors), 400

    add_comment(name, message)
    return redirect(url_for("pages.board"), code=303)


def render_comment_form(name="", message="", errors=None):
    return render_template(
        "index.html",
        name=name,
        message=message,
        errors=errors or {},
        name_limit=NAME_LIMIT,
        message_limit=MESSAGE_LIMIT,
    )


@pages.get("/api/comments")
def api_comments():
    return jsonify([
        {"name": row["name"], "message": row["message"]} for row in get_all_comments()
    ])


@pages.get("/board")
def board():
    return render_template("board.html", comments=get_all_comments())


def create_app(config=None):
    app = Flask(__name__)
    app.config.from_mapping(
        BOARD_DB=os.environ.get("BOARD_DB", Path(__file__).with_name("board.db")),
        MAX_CONTENT_LENGTH=64 * 1024,
    )
    if config is not None:
        app.config.update(config)
    app.register_blueprint(pages)

    with app.app_context():
        init_db()

    return app


app = create_app()


if __name__ == "__main__":
    app.run()
