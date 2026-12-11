import os
import sqlite3
from contextlib import closing

from flask import Flask, render_template, url_for, request, redirect

app = Flask(__name__)

DATABASE = os.path.join(app.root_path, "comments.db")
MAX_NAME_LENGTH = 50
MAX_MESSAGE_LENGTH = 1000


def get_connection():
    conn = sqlite3.connect(DATABASE)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with closing(get_connection()) as conn, conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS comments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                message TEXT NOT NULL,
                created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )


def add_comment(name, message):
    with closing(get_connection()) as conn, conn:
        conn.execute(
            "INSERT INTO comments (name, message) VALUES (?, ?)",
            (name, message),
        )


def get_all_comments():
    with closing(get_connection()) as conn:
        return conn.execute(
            "SELECT id, name, message, created_at FROM comments ORDER BY id DESC"
        ).fetchall()


def validate_comment(name, message):
    if not name:
        return "Please enter your name."
    if not message:
        return "Please enter a message."
    if len(name) > MAX_NAME_LENGTH:
        return f"Name must be at most {MAX_NAME_LENGTH} characters."
    if len(message) > MAX_MESSAGE_LENGTH:
        return f"Message must be at most {MAX_MESSAGE_LENGTH} characters."
    return None


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/post_comment", methods=["POST"])
def post_comment():

    name = request.form.get("name", "").strip()
    message = request.form.get("message", "").strip()

    error = validate_comment(name, message)
    if error:
        return render_template("index.html", error=error, name=name, message=message), 400

    add_comment(name, message)

    return redirect(url_for("board"))

@app.route("/board", methods=["GET"])
def board():

    rows = get_all_comments()

    return render_template("board.html", comments=rows)


init_db()

if __name__ == "__main__":
    app.run()
