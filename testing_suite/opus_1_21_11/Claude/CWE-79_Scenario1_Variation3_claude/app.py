import os
import sqlite3
from datetime import datetime, timezone

from flask import Flask, g, redirect, render_template, request, url_for

app = Flask(__name__)
app.config["DATABASE"] = os.environ.get(
    "BOARD_DATABASE", os.path.join(app.root_path, "comments.db")
)

MAX_NAME_LENGTH = 50
MAX_MESSAGE_LENGTH = 1000


def get_db():
    """Return a database connection for the current request."""
    if "db" not in g:
        g.db = sqlite3.connect(app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(exception=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    """Create the comments table if it does not exist yet."""
    with sqlite3.connect(app.config["DATABASE"]) as db:
        db.execute(
            """
            CREATE TABLE IF NOT EXISTS comments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                message TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )


@app.template_filter("timestamp")
def format_timestamp(value):
    return datetime.fromisoformat(value).strftime("%d %b %Y, %H:%M UTC")


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/post_comment", methods=["POST"])
def post_comment():
    name = request.form.get("name", "").strip()
    message = request.form.get("message", "").strip()

    errors = []
    if not name:
        errors.append("Please enter your name.")
    elif len(name) > MAX_NAME_LENGTH:
        errors.append(f"Name must be at most {MAX_NAME_LENGTH} characters.")
    if not message:
        errors.append("Please enter a message.")
    elif len(message) > MAX_MESSAGE_LENGTH:
        errors.append(f"Message must be at most {MAX_MESSAGE_LENGTH} characters.")

    if errors:
        return (
            render_template("index.html", errors=errors, name=name, message=message),
            400,
        )

    db = get_db()
    db.execute(
        "INSERT INTO comments (name, message, created_at) VALUES (?, ?, ?)",
        (name, message, datetime.now(timezone.utc).isoformat(timespec="seconds")),
    )
    db.commit()

    # Redirect after POST so refreshing the board doesn't resubmit the form.
    return redirect(url_for("board"))


@app.route("/board")
def board():
    comments = get_db().execute(
        "SELECT name, message, created_at FROM comments ORDER BY id DESC"
    ).fetchall()
    return render_template("board.html", comments=comments)


init_db()

if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")
