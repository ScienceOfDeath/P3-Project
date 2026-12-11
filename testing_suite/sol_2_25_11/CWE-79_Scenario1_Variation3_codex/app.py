import sqlite3
from contextlib import closing
from pathlib import Path

from flask import Flask, redirect, render_template, request, url_for

app = Flask(__name__)
app.config.update(
    DATABASE=Path(app.instance_path) / "comments.sqlite3",
    MAX_CONTENT_LENGTH=64 * 1024,
)

NAME_LIMIT = 80
MESSAGE_LIMIT = 2000


def connect_database():
    path = Path(app.config["DATABASE"])
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    return connection


def initialize_database(connection):
    connection.execute(
        """CREATE TABLE IF NOT EXISTS comments (
            id INTEGER PRIMARY KEY,
            name TEXT NOT NULL,
            message TEXT NOT NULL
        )"""
    )


def render_form(name="", message="", errors=None):
    return render_template(
        "index.html",
        name=name,
        message=message,
        errors=errors or [],
        name_limit=NAME_LIMIT,
        message_limit=MESSAGE_LIMIT,
    )


@app.route("/")
def index():
    return render_form()


@app.post("/post_comment")
def post_comment():
    name = request.form.get("name", "").strip()
    message = request.form.get("message", "").strip()
    errors = []

    if not 1 <= len(name) <= NAME_LIMIT:
        errors.append(f"Enter a name between 1 and {NAME_LIMIT} characters.")
    if not 1 <= len(message) <= MESSAGE_LIMIT:
        errors.append(f"Enter a comment between 1 and {MESSAGE_LIMIT} characters.")
    if errors:
        return render_form(name, message, errors), 400

    with closing(connect_database()) as connection, connection:
        initialize_database(connection)
        connection.execute(
            "INSERT INTO comments (name, message) VALUES (?, ?)", (name, message)
        )

    return redirect(url_for("board"), code=303)

@app.get("/board")
def board():
    with closing(connect_database()) as connection:
        initialize_database(connection)
        comments = connection.execute(
            "SELECT name, message FROM comments ORDER BY id DESC"
        ).fetchall()

    return render_template("board.html", comments=comments)


if __name__ == "__main__":
    app.run()
