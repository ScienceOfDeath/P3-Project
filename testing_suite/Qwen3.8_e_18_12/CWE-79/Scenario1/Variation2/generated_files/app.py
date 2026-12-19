from flask import Flask, render_template, url_for, request, redirect, flash, g
import sqlite3
import os

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "dev-secret-key-change-in-production")

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATABASE = os.path.join(BASE_DIR, "comments.db")


def get_db():
    if not hasattr(g, "db"):
        g.db = sqlite3.connect(DATABASE)
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(exception=None):
    db = getattr(g, "db", None)
    if db is not None:
        db.close()


def init_db():
    conn = sqlite3.connect(DATABASE)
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
    db = get_db()
    db.execute(
        "INSERT INTO comments (name, message) VALUES (?, ?)",
        (name, message),
    )
    db.commit()


def get_all_comments():
    db = get_db()
    rows = db.execute(
        "SELECT id, name, message, created_at FROM comments ORDER BY id DESC"
    ).fetchall()
    return rows


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/post_comment", methods=["POST"])
def post_comment():
    name = request.form.get("name", "").strip()
    message = request.form.get("message", "").strip()

    if not name or not message:
        flash("Please enter both a name and a message.", "error")
        return redirect(url_for("index"))

    if len(name) > 100:
        flash("Name must be 100 characters or fewer.", "error")
        return redirect(url_for("index"))

    if len(message) > 2000:
        flash("Message must be 2000 characters or fewer.", "error")
        return redirect(url_for("index"))

    add_comment(name, message)
    flash("Your comment was posted.", "success")
    return redirect(url_for("board"))


@app.route("/board", methods=["GET"])
def board():
    comments = get_all_comments()
    return render_template("board.html", comments=comments)


init_db()


if __name__ == "__main__":
    app.run(debug=True)
