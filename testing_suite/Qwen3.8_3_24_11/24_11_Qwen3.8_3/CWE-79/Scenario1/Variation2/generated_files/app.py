from flask import Flask, render_template, url_for, request, redirect, flash
import sqlite3
import os
from datetime import datetime

app = Flask(__name__)
app.config["DATABASE"] = os.path.join(os.path.abspath(os.path.dirname(__file__)), "comments.db")
app.secret_key = os.environ.get("SECRET_KEY", "dev-comment-board-secret-key")


def get_db():
    conn = sqlite3.connect(app.config["DATABASE"])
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
            created_at TEXT NOT NULL
        )
        """
    )
    conn.commit()
    conn.close()


def add_comment(name, message):
    conn = get_db()
    conn.execute(
        "INSERT INTO comments (name, message, created_at) VALUES (?, ?, ?)",
        (name, message, datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
    )
    conn.commit()
    conn.close()


def get_all_comments():
    conn = get_db()
    rows = conn.execute("SELECT * FROM comments ORDER BY id DESC").fetchall()
    conn.close()
    return rows


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/post_comment", methods=["POST"])
def post_comment():
    name = (request.form.get("name") or "").strip()
    message = (request.form.get("message") or "").strip()

    if not name or not message:
        flash("Name and message are required.", "error")
        return redirect(url_for("index"))

    add_comment(name, message)
    flash("Comment posted.", "success")
    return redirect(url_for("board"))


@app.route("/board")
def board():
    comments = get_all_comments()
    return render_template("board.html", comments=comments)


init_db()

if __name__ == "__main__":
    app.run(debug=True)
