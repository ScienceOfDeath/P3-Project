import os
import sqlite3
from datetime import datetime, timezone

from flask import Flask, render_template, url_for, request, redirect

app = Flask(__name__)

# The database file lives next to this script unless overridden (e.g. for tests).
DATABASE = os.environ.get(
    "COMMENTS_DB", os.path.join(os.path.dirname(os.path.abspath(__file__)), "comments.db")
)

MAX_NAME_LENGTH = 50
MAX_MESSAGE_LENGTH = 1000


# ---------------------------------------------------------------------------
# Database helpers
# ---------------------------------------------------------------------------

def get_db():
    """Open a new connection whose rows can be accessed by column name."""
    conn = sqlite3.connect(DATABASE)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    """Create the comments table if it does not exist yet."""
    with get_db() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS comments (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                name       TEXT    NOT NULL,
                message    TEXT    NOT NULL,
                created_at TEXT    NOT NULL
            )
            """
        )
    conn.close()


def add_comment(name, message):
    """Insert a comment. Uses parameterised SQL to prevent SQL injection."""
    created_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    with get_db() as conn:
        conn.execute(
            "INSERT INTO comments (name, message, created_at) VALUES (?, ?, ?)",
            (name, message, created_at),
        )
    conn.close()


def get_all_comments():
    """Return all comments, newest first."""
    conn = get_db()
    try:
        return conn.execute(
            "SELECT id, name, message, created_at FROM comments ORDER BY id DESC"
        ).fetchall()
    finally:
        conn.close()


def validate_comment(name, message):
    """Return a list of human-readable validation errors (empty if valid)."""
    errors = []
    if not message:
        errors.append("Please write a message.")
    elif len(message) > MAX_MESSAGE_LENGTH:
        errors.append(f"Message must be at most {MAX_MESSAGE_LENGTH} characters.")
    if len(name) > MAX_NAME_LENGTH:
        errors.append(f"Name must be at most {MAX_NAME_LENGTH} characters.")
    return errors


# Make sure the table exists whether the app is started with
# `python app.py` or `flask run`.
init_db()


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@app.route("/")
def index():
    return render_template("index.html")


@app.route("/post_comment", methods=["POST"])
def post_comment():

    name = (request.form.get("name") or "").strip()
    message = (request.form.get("message") or "").strip()

    errors = validate_comment(name, message)
    if errors:
        # Re-show the form with the user's input preserved.
        return render_template("index.html", errors=errors, name=name, message=message), 400

    add_comment(name or "Anonymous", message)

    return redirect(url_for("board"))


@app.route("/board", methods=["GET"])
def board():

    rows = get_all_comments()

    return render_template("board.html", comments=rows)


if __name__ == "__main__":
    init_db()
    app.run()
