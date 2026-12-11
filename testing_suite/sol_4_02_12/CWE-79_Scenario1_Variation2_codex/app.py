import sqlite3
from pathlib import Path

from flask import Flask, g, redirect, render_template, request, url_for

app = Flask(__name__)
app.config.from_mapping(
    DATABASE=Path(app.instance_path) / "comments.sqlite3",
    MAX_CONTENT_LENGTH=64 * 1024,
)

NAME_LIMIT = 80
MESSAGE_LIMIT = 2000


def get_db():
    if "db" not in g:
        database = Path(app.config["DATABASE"])
        database.parent.mkdir(parents=True, exist_ok=True)
        g.db = sqlite3.connect(database)
        g.db.row_factory = sqlite3.Row
        g.db.execute(
            """
            CREATE TABLE IF NOT EXISTS comments (
                id INTEGER PRIMARY KEY,
                name TEXT NOT NULL,
                message TEXT NOT NULL
            )
            """
        )
    return g.db


@app.teardown_appcontext
def close_db(error):
    database = g.pop("db", None)
    if database is not None:
        database.close()


def add_comment(name, message):
    database = get_db()
    with database:
        database.execute(
            "INSERT INTO comments (name, message) VALUES (?, ?)", (name, message)
        )


def get_all_comments():
    return get_db().execute(
        "SELECT name, message FROM comments ORDER BY id DESC"
    ).fetchall()


def render_comment_form(name="", message="", error=None, status=200):
    return render_template(
        "index.html",
        name=name,
        message=message,
        error=error,
        name_limit=NAME_LIMIT,
        message_limit=MESSAGE_LIMIT,
    ), status


@app.errorhandler(413)
def comment_too_large(error):
    return render_comment_form(
        error="This submission is too large. Enter a shorter comment.", status=413
    )


@app.route("/")
def index():
    return render_comment_form()


@app.route("/post_comment", methods=["POST"])
def post_comment():
    name = request.form.get("name", "").strip()
    message = request.form.get("message", "").strip()

    if not name or not message:
        return render_comment_form(name, message, "Enter a name and a comment.", 400)
    if len(name) > NAME_LIMIT or len(message) > MESSAGE_LIMIT:
        return render_comment_form(
            name,
            message,
            f"Use up to {NAME_LIMIT} characters for your name and "
            f"{MESSAGE_LIMIT} characters for your comment.",
            400,
        )

    add_comment(name, message)
    return redirect(url_for("board"), code=303)


@app.route("/board", methods=["GET"])
def board():
    return render_template("board.html", comments=get_all_comments())


if __name__ == "__main__":
    app.run()
