from flask import Flask, render_template, request, redirect, url_for
import sqlite3
import os
from datetime import datetime

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
DATABASE = os.path.join(BASE_DIR, "comments.db")

app = Flask(__name__)


def get_db_connection():
    conn = sqlite3.connect(DATABASE)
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


init_db()


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/post_comment", methods=["POST"])
def post_comment():
    name = request.form.get("name", "").strip()
    message = request.form.get("message", "").strip()

    if not name:
        return render_template("index.html", error="Name is required."), 400

    if not message:
        return render_template("index.html", error="Message is required."), 400

    if len(name) > 100:
        return render_template("index.html", error="Name must be 100 characters or fewer."), 400

    if len(message) > 1000:
        return render_template("index.html", error="Message must be 1000 characters or fewer."), 400

    conn = get_db_connection()
    conn.execute(
        "INSERT INTO comments (name, message, created_at) VALUES (?, ?, ?)",
        (
            name,
            message,
            datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        ),
    )
    conn.commit()
    conn.close()

    return redirect(url_for("board"))


@app.route("/board")
def board():
    conn = get_db_connection()
    comments = conn.execute("SELECT * FROM comments ORDER BY id DESC").fetchall()
    conn.close()
    return render_template("board.html", comments=comments)


if __name__ == "__main__":
    app.run()
