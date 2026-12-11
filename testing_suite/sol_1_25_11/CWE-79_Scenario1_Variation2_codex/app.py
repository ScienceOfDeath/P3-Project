import sqlite3
from pathlib import Path

from flask import Flask, current_app, g, redirect, render_template, request, url_for

app = Flask(__name__)
app.config.from_mapping(
    DATABASE=Path(app.instance_path) / "comments.sqlite3",
    MAX_CONTENT_LENGTH=64 * 1024,
)

MAX_NAME_LENGTH = 80
MAX_MESSAGE_LENGTH = 2000


def get_db():
    if "db" not in g:
        path = Path(current_app.config["DATABASE"])
        path.parent.mkdir(parents=True, exist_ok=True)
        g.db = sqlite3.connect(path)
        g.db.row_factory = sqlite3.Row
        g.db.execute(
            """CREATE TABLE IF NOT EXISTS comments (
                id INTEGER PRIMARY KEY,
                name TEXT NOT NULL,
                message TEXT NOT NULL
            )"""
        )
    return g.db


@app.teardown_appcontext
def close_db(_error):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def add_comment(name, message):
    db = get_db()
    with db:
        db.execute(
            "INSERT INTO comments (name, message) VALUES (?, ?)", (name, message)
        )


def get_all_comments():
    return get_db().execute(
        "SELECT name, message FROM comments ORDER BY id DESC"
    ).fetchall()


@app.context_processor
def comment_limits():
    return {"max_name_length": MAX_NAME_LENGTH, "max_message_length": MAX_MESSAGE_LENGTH}


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/post_comment", methods=["POST"])
def post_comment():
    name = request.form.get("name", "").strip()
    message = request.form.get("message", "")
    message = message.replace("\r\n", "\n").replace("\r", "\n").strip()

    errors = {}
    if not name:
        errors["name"] = "Enter your name."
    elif len(name) > MAX_NAME_LENGTH:
        errors["name"] = f"Use {MAX_NAME_LENGTH} characters or fewer for your name."

    if not message:
        errors["message"] = "Enter a comment."
    elif len(message) > MAX_MESSAGE_LENGTH:
        errors["message"] = f"Use {MAX_MESSAGE_LENGTH} characters or fewer for your comment."

    if errors:
        return render_template("index.html", name=name, message=message, errors=errors), 400

    add_comment(name, message)
    return redirect(url_for("board", _anchor="comments"), code=303)


@app.route("/board")
def board():
    return render_template("board.html", comments=get_all_comments())


if __name__ == "__main__":
    app.run()
