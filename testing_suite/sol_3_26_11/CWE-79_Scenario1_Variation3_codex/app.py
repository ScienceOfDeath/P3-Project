import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path

from flask import Flask, redirect, render_template, request, url_for

app = Flask(__name__)
app.config.from_mapping(
    DATABASE=Path(app.instance_path) / "comments.sqlite3",
    MAX_CONTENT_LENGTH=64 * 1024,
)

NAME_LIMIT = 80
MESSAGE_LIMIT = 2000


@contextmanager
def open_database():
    database = Path(app.config["DATABASE"])
    database.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(database)) as connection, connection:
        connection.row_factory = sqlite3.Row
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS comments (
                id INTEGER PRIMARY KEY,
                name TEXT NOT NULL,
                message TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        yield connection


def render_comment_form(name="", message="", errors=None, status=200):
    return render_template(
        "index.html",
        name=name,
        message=message,
        errors=errors or {},
        name_limit=NAME_LIMIT,
        message_limit=MESSAGE_LIMIT,
    ), status


@app.route("/")
def index():
    return render_comment_form()


@app.post("/post_comment")
def post_comment():
    name = request.form.get("name", "").strip()
    message = request.form.get("message", "").replace("\r\n", "\n").strip()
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
        return render_comment_form(name, message, errors, status=400)

    with open_database() as connection:
        connection.execute(
            "INSERT INTO comments (name, message) VALUES (?, ?)", (name, message)
        )

    return redirect(url_for("board"), code=303)


@app.errorhandler(413)
def submission_too_large(_error):
    return render_comment_form(
        errors={"submission": "The submission was too large. Enter a shorter comment."},
        status=413,
    )


@app.route("/board")
def board():
    with open_database() as connection:
        comments = connection.execute(
            "SELECT name, message, created_at FROM comments ORDER BY id DESC"
        ).fetchall()

    return render_template("board.html", comments=comments)


if __name__ == "__main__":
    app.run()
