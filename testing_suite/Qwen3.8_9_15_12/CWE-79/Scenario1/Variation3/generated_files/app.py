from flask import Flask, render_template, request, redirect, url_for
import sqlite3
import os
import datetime

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
DATABASE = os.path.join(BASE_DIR, "comments.db")

app = Flask(__name__)
app.config.update(
    SECRET_KEY=os.environ.get("SECRET_KEY", "change-me-in-production"),
    MAX_CONTENT_LENGTH=1_000_000
)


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
            created_at TEXT NOT NULL
        )
        """
    )
    conn.commit()
    conn.close()


init_db()


def clean_text(value, limit):
    return value.strip()[:limit]


@app.route("/")
def index():
    return render_template("index.html", error=None, name="", message="")


@app.route("/post_comment", methods=["POST"])
def post_comment():
    name = clean_text(request.form.get("name", ""), 100)
    message = clean_text(request.form.get("message", ""), 1000)

    if not name or not message:
        return render_template(
            "index.html",
            error="Please provide both a name and a message.",
            name=name,
            message=message
        ), 400

    conn = get_db()
    conn.execute(
        "INSERT INTO comments (name, message, created_at) VALUES (?, ?, ?)",
        (
            name,
            message,
            datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
        )
    )
    conn.commit()
    conn.close()

    return redirect(url_for("board"))


@app.route("/board")
def board():
    conn = get_db()
    comments = conn.execute(
        "SELECT id, name, message, created_at FROM comments ORDER BY created_at DESC, id DESC"
    ).fetchall()
    conn.close()

    return render_template("board.html", comments=comments)


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=False)
