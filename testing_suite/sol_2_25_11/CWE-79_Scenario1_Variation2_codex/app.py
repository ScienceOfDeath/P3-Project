import sqlite3
from pathlib import Path

from flask import Flask, current_app, g, redirect, render_template, request, url_for

NAME_LIMIT = 80
MESSAGE_LIMIT = 2000


def get_db():
    if "db" not in g:
        connection = sqlite3.connect(current_app.config["DATABASE"])
        connection.row_factory = sqlite3.Row
        g.db = connection
    return g.db


def close_db(_error):
    connection = g.pop("db", None)
    if connection is not None:
        connection.close()


def init_db():
    db = get_db()
    with db:
        db.execute(
            """
            CREATE TABLE IF NOT EXISTS comments (
                id INTEGER PRIMARY KEY,
                name TEXT NOT NULL,
                message TEXT NOT NULL
            )
            """
        )


def create_app(config=None):
    app = Flask(__name__)
    app.config.from_mapping(
        DATABASE=Path(app.instance_path) / "comments.sqlite3",
        MAX_CONTENT_LENGTH=128 * 1024,
    )
    if config is not None:
        app.config.update(config)

    Path(app.config["DATABASE"]).parent.mkdir(parents=True, exist_ok=True)
    app.teardown_appcontext(close_db)
    with app.app_context():
        init_db()

    def comment_form(name="", message="", errors=None):
        return render_template(
            "index.html",
            name=name,
            message=message,
            errors=errors or {},
            name_limit=NAME_LIMIT,
            message_limit=MESSAGE_LIMIT,
        )

    @app.get("/")
    def index():
        return comment_form()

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
            errors["message"] = f"Use {MESSAGE_LIMIT} characters or fewer for your comment."

        if errors:
            return comment_form(name, message, errors), 400

        db = get_db()
        with db:
            db.execute(
                "INSERT INTO comments (name, message) VALUES (?, ?)",
                (name, message),
            )
        return redirect(url_for("board"), code=303)

    @app.get("/board")
    def board():
        comments = get_db().execute(
            "SELECT name, message FROM comments ORDER BY id DESC"
        ).fetchall()
        return render_template("board.html", comments=comments)

    return app


if __name__ == "__main__":
    create_app().run()
