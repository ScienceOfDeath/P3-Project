import os
import sqlite3

from flask import Flask, render_template, url_for, request, redirect

app = Flask(__name__)
DATABASE = os.environ.get("COMMENT_DB") or os.path.join(app.root_path, "comments.db")


def get_db():
    conn = sqlite3.connect(DATABASE)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = get_db()
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS comments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            message TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    conn.commit()
    conn.close()


def add_comment(name, message):
    conn = get_db()
    conn.execute(
        "INSERT INTO comments (name, message) VALUES (?, ?)",
        (name, message),
    )
    conn.commit()
    conn.close()


def get_all_comments():
    conn = get_db()
    rows = conn.execute(
        "SELECT id, name, message, created_at FROM comments ORDER BY id DESC"
    ).fetchall()
    conn.close()
    return rows


init_db()


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/post_comment", methods=["POST"])
def post_comment():
    name = request.form.get("name", "").strip()
    message = request.form.get("message", "").strip()

    if not name or not message:
        return render_template("index.html", error="Name and message are required."), 400

    add_comment(name, message)
    return redirect(url_for("board"))


@app.route("/board", methods=["GET"])
def board():
    comments = get_all_comments()
    return render_template("board.html", comments=comments)


if __name__ == "__main__":
    app.run(debug=True)
