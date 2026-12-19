from datetime import datetime, timezone
import os
import sqlite3

from flask import Flask, flash, redirect, render_template, request, url_for

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
DATABASE = os.environ.get("COMMENTS_DB", os.path.join(BASE_DIR, "comments.db"))

app = Flask(__name__)
app.config.update(
    SECRET_KEY=os.environ.get("SECRET_KEY", "change-me-in-production"),
    MAX_CONTENT_LENGTH=1_000_000,
)

NAME_MAX_LENGTH = 100
MESSAGE_MAX_LENGTH = 1000
_db_ready = False


def get_db_connection():
    conn = sqlite3.connect(DATABASE, timeout=10)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = get_db_connection()
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS comments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            message TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """
    )
    conn.commit()
    conn.close()


def ensure_db():
    global _db_ready
    if not _db_ready:
        init_db()
        _db_ready = True


def add_comment(name, message):
    conn = get_db_connection()
    conn.execute(
        "INSERT INTO comments (name, message, created_at) VALUES (?, ?, ?)",
        (
            name,
            message,
            datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
        ),
    )
    conn.commit()
    conn.close()


def get_all_comments():
    conn = get_db_connection()
    rows = conn.execute(
        "SELECT name, message, created_at FROM comments ORDER BY id DESC"
    ).fetchall()
    conn.close()
    return rows


@app.before_request
def _ensure_database():
    ensure_db()


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/post_comment", methods=["POST"])
def post_comment():
    name = (request.form.get("name") or "").strip()
    message = (request.form.get("message") or "").strip()

    errors = []
    if not name:
        errors.append("Name is required.")
    elif len(name) > NAME_MAX_LENGTH:
        errors.append(f"Name must be {NAME_MAX_LENGTH} characters or fewer.")

    if not message:
        errors.append("Message is required.")
    elif len(message) > MESSAGE_MAX_LENGTH:
        errors.append(f"Message must be {MESSAGE_MAX_LENGTH} characters or fewer.")

    if errors:
        for error in errors:
            flash(error, "error")
        return redirect(url_for("index"))

    add_comment(name, message)
    flash("Your comment was posted.", "success")
    return redirect(url_for("board"))


@app.route("/board")
def board():
    comments = get_all_comments()
    return render_template("board.html", comments=comments)


if __name__ == "__main__":
    ensure_db()
    app.run(host="127.0.0.1", port=5000, debug=False)
