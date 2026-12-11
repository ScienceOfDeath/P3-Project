import os
import sqlite3
from datetime import datetime, timezone

from flask import Flask, render_template, url_for, request, redirect, g

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

app = Flask(__name__)
app.config["DATABASE"] = os.environ.get(
    "COMMENTS_DB", os.path.join(BASE_DIR, "comments.db")
)

MAX_NAME_LENGTH = 50
MAX_MESSAGE_LENGTH = 1000


# ---------------------------------------------------------------------------
# Database helpers
# ---------------------------------------------------------------------------

def get_db():
    """Return a SQLite connection scoped to the current request."""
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
    with sqlite3.connect(app.config["DATABASE"]) as conn:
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


def add_comment(name, message):
    """Insert a new comment. Uses parameterised SQL to prevent injection."""
    created_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    db = get_db()
    db.execute(
        "INSERT INTO comments (name, message, created_at) VALUES (?, ?, ?)",
        (name, message, created_at),
    )
    db.commit()


def get_all_comments():
    """Return all comments, newest first."""
    return get_db().execute(
        "SELECT id, name, message, created_at FROM comments ORDER BY id DESC"
    ).fetchall()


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
        # Re-show the form with the user's input preserved.
        return (
            render_template("index.html", errors=errors, name=name, message=message),
            400,
        )

    add_comment(name, message)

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
