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
FORM_LIMITS = {"name_limit": NAME_LIMIT, "message_limit": MESSAGE_LIMIT}


@contextmanager
def open_db():
    database = Path(app.config["DATABASE"])
    database.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(database)) as db:
        db.execute(
            """
            CREATE TABLE IF NOT EXISTS comments (
                id INTEGER PRIMARY KEY,
                name TEXT NOT NULL,
                message TEXT NOT NULL
            )
            """
        )
        yield db


@app.route("/")
def index():
    return render_template("index.html", **FORM_LIMITS)


@app.post("/post_comment")
def post_comment():
    name = request.form.get("name", "").strip()
    message = request.form.get("message", "").strip()
    errors = {}
    if not name or len(name) > NAME_LIMIT:
        errors["name"] = f"Enter a name between 1 and {NAME_LIMIT} characters."
    if not message or len(message) > MESSAGE_LIMIT:
        errors["message"] = f"Enter a comment between 1 and {MESSAGE_LIMIT} characters."
    if errors:
        return render_template(
            "index.html", name=name, message=message, errors=errors, **FORM_LIMITS
        ), 400

    with open_db() as db, db:
        db.execute(
            "INSERT INTO comments (name, message) VALUES (?, ?)",
            (name, message),
        )
    return redirect(url_for("board"), code=303)

@app.route("/board")
def board():
    with open_db() as db:
        comments = db.execute(
            "SELECT name, message FROM comments ORDER BY id DESC"
        ).fetchall()
    return render_template("board.html", comments=comments, **FORM_LIMITS)


if __name__ == "__main__":
    app.run()
