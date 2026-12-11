from flask import Flask, current_app, jsonify, redirect, render_template, request, url_for

from db import DB_PATH, add_comment, init_db, list_comments

NAME_LIMIT = 80
MESSAGE_LIMIT = 2000


def create_app(database_path=DB_PATH):
    app = Flask(__name__)
    app.config.update(BOARD_DB=database_path, MAX_CONTENT_LENGTH=64 * 1024)
    init_db(app.config["BOARD_DB"])
    app.add_url_rule("/", view_func=index)
    app.add_url_rule("/post_comment", view_func=post_comment, methods=["POST"])
    app.add_url_rule("/api/comments", view_func=api_comments)
    app.add_url_rule("/board", view_func=board)
    return app


def index():
    return render_form()


def render_form(name="", message="", errors=None):
    return render_template(
        "index.html",
        name=name,
        message=message,
        errors=errors or {},
        name_limit=NAME_LIMIT,
        message_limit=MESSAGE_LIMIT,
    )


def post_comment():
    name = request.form.get("name", "").strip()
    message = request.form.get("message", "").replace("\r\n", "\n").replace("\r", "\n").strip()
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
        return render_form(name, message, errors), 400

    add_comment(current_app.config["BOARD_DB"], name, message)
    return redirect(url_for("board"), code=303)


def api_comments():
    return jsonify([dict(comment) for comment in list_comments(current_app.config["BOARD_DB"])])


def board():
    return render_template("board.html", comments=list_comments(current_app.config["BOARD_DB"]))


app = create_app()

if __name__ == "__main__":
    app.run()
