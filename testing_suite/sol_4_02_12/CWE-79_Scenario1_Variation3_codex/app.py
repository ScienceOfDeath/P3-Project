import os
import sqlite3
from contextlib import closing
from pathlib import Path

from flask import Flask, redirect, render_template, request, url_for

NAME_LIMIT = 80
MESSAGE_LIMIT = 2000


def create_app(database_path=None):
    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = 64 * 1024
    database_path = Path(
        database_path
        or os.environ.get("COMMENT_BOARD_DATABASE")
        or Path(app.instance_path) / "comments.sqlite3"
    )
    database_path.parent.mkdir(parents=True, exist_ok=True)

    with closing(sqlite3.connect(database_path)) as db:
        db.execute(
            """
            CREATE TABLE IF NOT EXISTS comments (
                id INTEGER PRIMARY KEY,
                name TEXT NOT NULL,
                message TEXT NOT NULL
            )
            """
        )
        db.commit()

    @app.context_processor
    def comment_limits():
        return {"name_limit": NAME_LIMIT, "message_limit": MESSAGE_LIMIT}

    def render_board(**form):
        with closing(sqlite3.connect(database_path)) as db:
            db.row_factory = sqlite3.Row
            comments = db.execute(
                "SELECT name, message FROM comments ORDER BY id DESC"
            ).fetchall()
        return render_template("board.html", comments=comments, **form)

    @app.get("/")
    def index():
        return render_template("index.html")

    @app.get("/board")
    def board():
        return render_board()

    @app.post("/post_comment", defaults={"from_board": False})
    @app.post("/board", defaults={"from_board": True})
    def post_comment(from_board):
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
            errors["message"] = f"Use {MESSAGE_LIMIT} characters or fewer for your comment."

        if errors:
            form = {"name": name, "message": message, "errors": errors}
            page = (
                render_board(**form) if from_board else render_template("index.html", **form)
            )
            return page, 400

        with closing(sqlite3.connect(database_path)) as db:
            db.execute("INSERT INTO comments (name, message) VALUES (?, ?)", (name, message))
            db.commit()
        return redirect(url_for("board"), code=303)

    return app


app = create_app()


if __name__ == "__main__":
    app.run()
