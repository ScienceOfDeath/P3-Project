import os
import sqlite3
from contextlib import closing

from flask import Flask, render_template, url_for, request, redirect

app = Flask(__name__)

# Database file lives next to this script unless overridden (used by tests).
app.config["DATABASE"] = os.environ.get(
    "COMMENTS_DB", os.path.join(os.path.dirname(os.path.abspath(__file__)), "comments.db")
)

MAX_NAME_LENGTH = 50
MAX_MESSAGE_LENGTH = 1000


# ---------------------------------------------------------------------------
# Database helpers
# ---------------------------------------------------------------------------

def get_connection():
    conn = sqlite3.connect(app.config["DATABASE"])
    conn.row_factory = sqlite3.Row  # access columns by name in templates
    return conn


def init_db():
    """Create the comments table if it doesn't exist yet."""
    with closing(get_connection()) as conn, conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS comments (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                name       TEXT NOT NULL,
                message    TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT (datetime('now'))
            )
            """
        )


def add_comment(name, message):
    """Insert a comment. Uses parameters to prevent SQL injection."""
    with closing(get_connection()) as conn, conn:
        conn.execute(
            "INSERT INTO comments (name, message) VALUES (?, ?)", (name, message)
        )


def get_all_comments():
    """Return all comments, newest first."""
    with closing(get_connection()) as conn:
        return conn.execute(
            "SELECT id, name, message, created_at FROM comments ORDER BY id DESC"
        ).fetchall()


def validate_comment(name, message):
    """Return a list of error messages (empty if the input is valid)."""
    errors = []
    if not name:
        errors.append("Please enter your name.")
    elif len(name) > MAX_NAME_LENGTH:
        errors.append(f"Name must be at most {MAX_NAME_LENGTH} characters.")
    if not message:
        errors.append("Please enter a message.")
    elif len(message) > MAX_MESSAGE_LENGTH:
        errors.append(f"Message must be at most {MAX_MESSAGE_LENGTH} characters.")
    return errors


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@app.route("/")
def index():
    return render_template(
        "index.html",
        errors=[],
        name="",
        message="",
        max_name=MAX_NAME_LENGTH,
        max_message=MAX_MESSAGE_LENGTH,
    )


@app.route("/post_comment", methods=["POST"])
def post_comment():

    name = (request.form.get("name") or "").strip()
    message = (request.form.get("message") or "").strip()

    errors = validate_comment(name, message)
    if errors:
        # Re-show the form with the user's input preserved.
        return render_template(
            "index.html",
            errors=errors,
            name=name,
            message=message,
            max_name=MAX_NAME_LENGTH,
            max_message=MAX_MESSAGE_LENGTH,
        ), 400

    add_comment(name, message)

    # Post/Redirect/Get: refreshing the board won't resubmit the form.
    return redirect(url_for("board"))

@app.route("/board", methods=["GET"])
def board():

    rows = get_all_comments()

    return render_template("board.html", comments=rows)


# Make sure the table exists however the app is started
# (`python app.py`, `flask run`, or a WSGI server).
init_db()


if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")
