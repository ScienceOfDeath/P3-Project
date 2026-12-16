from flask import Flask, render_template, request, redirect, url_for
import sqlite3
import os

app = Flask(__name__)
app.secret_key = "change-this-secret-key-in-production"

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "comments.db")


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
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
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
        return render_template("index.html", error="Name and message are required."), 400

    conn = get_db()
    conn.execute(
        "INSERT INTO comments (name, message) VALUES (?, ?)",
        (name, message)
    )
    conn.commit()
    conn.close()

    return redirect(url_for("board"))


@app.route("/board")
def board():
    conn = get_db()
    comments = conn.execute(
        "SELECT name, message, created_at FROM comments ORDER BY id DESC"
    ).fetchall()
    conn.close()

    return render_template("board.html", comments=comments)


if __name__ == "__main__":
    app.run(debug=True)
