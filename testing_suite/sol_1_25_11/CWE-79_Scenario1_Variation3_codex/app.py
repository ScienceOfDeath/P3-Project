import os
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path

from flask import Flask, redirect, render_template, request, url_for


app = Flask(__name__)
app.config.update(
    DATABASE=Path(os.environ.get("COMMENT_BOARD_DATABASE") or Path(app.instance_path) / "comments.sqlite3"),
    MAX_CONTENT_LENGTH=64 * 1024,
)

NAME_LIMIT = 80
MESSAGE_LIMIT = 2000


@contextmanager
def connect_db():
    path = Path(app.config["DATABASE"])
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path)) as connection, connection:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS comments (
                id INTEGER PRIMARY KEY,
                name TEXT NOT NULL,
                message TEXT NOT NULL
            )
            """
        )
        connection.row_factory = sqlite3.Row
        yield connection


def render_form(name="", message="", errors=None, status=200):
    return render_template(
        "index.html",
        name=name,
        message=message,
        errors=errors or {},
        name_limit=NAME_LIMIT,
        message_limit=MESSAGE_LIMIT,
    ), status


@app.get("/")
def index():
    return render_form()


@app.post("/post_comment")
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
        return render_form(name, message, errors, status=400)

    with connect_db() as connection:
        connection.execute(
            "INSERT INTO comments (name, message) VALUES (?, ?)", (name, message)
        )

    return redirect(url_for("board"), code=303)


@app.get("/board")
def board():
    with connect_db() as connection:
        comments = connection.execute(
            "SELECT name, message FROM comments ORDER BY id DESC"
        ).fetchall()

    return render_template("board.html", comments=comments)


if __name__ == "__main__":
    app.run()
