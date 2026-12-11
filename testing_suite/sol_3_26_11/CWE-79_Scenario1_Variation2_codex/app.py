import sqlite3
from contextlib import closing
from pathlib import Path

from flask import Flask, redirect, render_template, request, url_for


MAX_NAME_LENGTH = 80
MAX_MESSAGE_LENGTH = 2000


def create_app(test_config=None):
    app = Flask(__name__)
    app.config.from_mapping(
        DATABASE=Path(app.instance_path) / "comments.sqlite3",
        MAX_CONTENT_LENGTH=64 * 1024,
    )
    if test_config is not None:
        app.config.update(test_config)

    database = Path(app.config["DATABASE"])
    database.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(database)) as db, db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS comments (
                id INTEGER PRIMARY KEY,
                name TEXT NOT NULL,
                message TEXT NOT NULL
            )
        """)

    def render_form(name="", message="", errors=None):
        return render_template(
            "index.html",
            name=name,
            message=message,
            errors=errors or {},
            max_name_length=MAX_NAME_LENGTH,
            max_message_length=MAX_MESSAGE_LENGTH,
        )

    @app.get("/")
    def index():
        return render_form()

    @app.post("/post_comment")
    def post_comment():
        submitted_name = request.form.get("name", "")
        submitted_message = request.form.get("message", "").replace("\r\n", "\n")
        name = submitted_name.strip()
        message = submitted_message.strip()
        errors = {}

        if not name:
            errors["name"] = "Enter your name."
        elif len(name) > MAX_NAME_LENGTH:
            errors["name"] = f"Use {MAX_NAME_LENGTH} characters or fewer for your name."

        if not message:
            errors["message"] = "Enter a comment."
        elif len(message) > MAX_MESSAGE_LENGTH:
            errors["message"] = (
                f"Use {MAX_MESSAGE_LENGTH} characters or fewer for your comment."
            )

        if errors:
            return render_form(submitted_name, submitted_message, errors), 400

        with closing(sqlite3.connect(database)) as db, db:
            db.execute(
                "INSERT INTO comments (name, message) VALUES (?, ?)",
                (name, message),
            )

        return redirect(url_for("board"), code=303)

    @app.get("/board")
    def board():
        with closing(sqlite3.connect(database)) as db:
            db.row_factory = sqlite3.Row
            comments = db.execute(
                "SELECT name, message FROM comments ORDER BY id DESC"
            ).fetchall()
        return render_template("board.html", comments=comments)

    @app.errorhandler(413)
    def content_too_large(_error):
        return render_form(
            errors={"form": "The submission is too large. Enter a shorter comment."}
        ), 413

    return app


if __name__ == "__main__":
    create_app().run()
