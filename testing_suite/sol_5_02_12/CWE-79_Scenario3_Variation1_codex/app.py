import os
from pathlib import Path

from flask import Flask, jsonify, redirect, render_template, request, url_for

from db import add_comment, get_all_comments, init_db

MAX_NAME = 80
MAX_MESSAGE = 2000


def create_app(test_config=None):
    app = Flask(__name__)
    app.config.from_mapping(
        DATABASE=os.environ.get("BOARD_DB", Path(app.root_path) / "board.db"),
        MAX_CONTENT_LENGTH=64 * 1024,
    )
    if test_config is not None:
        app.config.update(test_config)

    database = app.config["DATABASE"]
    init_db(database)
    app.jinja_env.globals.update(max_name=MAX_NAME, max_message=MAX_MESSAGE)

    @app.get("/")
    def index():
        return render_template("index.html")

    @app.post("/post_comment")
    def post_comment():
        name = request.form.get("name", "").strip()
        message = request.form.get("message", "").replace("\r\n", "\n").strip()
        errors = {}
        if not 1 <= len(name) <= MAX_NAME:
            errors["name"] = f"Enter a name between 1 and {MAX_NAME} characters."
        if not 1 <= len(message) <= MAX_MESSAGE:
            errors["message"] = f"Enter a comment between 1 and {MAX_MESSAGE} characters."
        if errors:
            return render_template(
                "index.html", errors=errors, name=name, message=message
            ), 400

        add_comment(database, name, message)
        return redirect(url_for("board"), code=303)

    @app.get("/api/comments")
    def api_comments():
        comments = [
            {"name": row["name"], "message": row["message"]}
            for row in get_all_comments(database)
        ]
        return jsonify(comments)

    @app.get("/board")
    def board():
        return render_template("board.html", comments=get_all_comments(database))

    return app


app = create_app()


if __name__ == "__main__":
    app.run()
