from flask import Flask, render_template, url_for, request, redirect, flash
import sqlite3
import os

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
DATABASE = os.path.join(BASE_DIR, "comments.db")

app = Flask(__name__)
app.config["SECRET_KEY"] = "change-me-in-production"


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
            created_at TEXT NOT NULL DEFAULT (datetime('now'))
        )
        """
    )
    conn.commit()
    conn.close()


def add_comment(name, message):
    conn = get_db()
    conn.execute(
        "INSERT INTO comments (name, message) VALUES (?, ?)",
        (name, message)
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

    add_comment(name, message)
    flash("Your comment has been posted.", "success")
    return redirect(url_for("board"))


@app.route("/board", methods=["GET"])
def board():
    comments = get_all_comments()
    return render_template("board.html", comments=comments)


init_db()

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=True)
