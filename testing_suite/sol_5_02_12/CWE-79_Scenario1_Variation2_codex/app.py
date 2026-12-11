import os
import sqlite3
from pathlib import Path

from flask import Flask, g, redirect, render_template, request, url_for


NAME_LIMIT = 80
MESSAGE_LIMIT = 2000

app = Flask(__name__)
app.config.from_mapping(
    DATABASE=os.environ.get("COMMENTS_DB") or Path(app.instance_path) / "comments.sqlite3",
    MAX_CONTENT_LENGTH=64 * 1024,
)


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(error):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    Path(app.config["DATABASE"]).parent.mkdir(parents=True, exist_ok=True)
    with app.app_context():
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


def render_form(name="", message="", errors=None):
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
        return render_form(name, message, errors), 400

    db = get_db()
    with db:
        cursor = db.execute(
            "INSERT INTO comments (name, message) VALUES (?, ?)", (name, message)
        )
    return redirect(url_for("board", _anchor=f"comment-{cursor.lastrowid}"), 303)


@app.get("/board")
def board():
    comments = get_db().execute(
        "SELECT id, name, message FROM comments ORDER BY id DESC"
    ).fetchall()
    return render_template("board.html", comments=comments)


@app.errorhandler(413)
def request_too_large(error):
    errors = {"message": "Your submission is too large. Enter a shorter comment."}
    return render_form(errors=errors), 413


init_db()

if __name__ == "__main__":
    app.run()
