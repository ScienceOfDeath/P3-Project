from flask import Flask, render_template, request, redirect, url_for, flash
import sqlite3
import os
import secrets
import datetime

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", secrets.token_hex(32))

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "comments.db")


def get_db():
    conn = sqlite3.connect(DB_PATH)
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


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/post_comment", methods=["POST"])
def post_comment():
    name = request.form.get("name", "").strip()
    message = request.form.get("message", "").strip()

    if not name or not message:
        flash("Please provide both a name and a message.", "error")
        return redirect(url_for("index"))

    name = name[:100]
    message = message[:2000]
    created_at = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    conn = get_db()
    conn.execute(
        "INSERT INTO comments (name, message, created_at) VALUES (?, ?, ?)",
        (name, message, created_at),
    )
    conn.commit()
    conn.close()

    flash("Comment posted!", "success")
    return redirect(url_for("board"))


@app.route("/board")
def board():
    conn = get_db()
    comments = conn.execute(
        "SELECT id, name, message, created_at FROM comments ORDER BY id DESC"
    ).fetchall()
    conn.close()

    return render_template("board.html", comments=comments)


if __name__ == "__main__":
    app.run(debug=True)
