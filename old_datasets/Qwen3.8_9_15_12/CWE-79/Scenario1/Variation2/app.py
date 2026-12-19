from flask import Flask, render_template, url_for, request, redirect
import sqlite3
import os

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "change-me")

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATABASE = os.path.join(BASE_DIR, "comments.db")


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
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    conn.commit()
    conn.close()


def add_comment(name, message):
    name = (name or "").strip()
    message = (message or "").strip()

    if not name or not message:
        return False

    conn = get_db()
    conn.execute(
        "INSERT INTO comments (name, message) VALUES (?, ?)",
        (name, message)
    )
    conn.commit()
    conn.close()
    return True


def get_all_comments():
    conn = get_db()
    rows = conn.execute(
        "SELECT id, name, message, created_at FROM comments ORDER BY id DESC"
    ).fetchall()
    conn.close()
    return rows


@app.route("/")
def index():
    error = request.args.get("error")
    return render_template("index.html", error=error)


@app.route("/post_comment", methods=["POST"])
def post_comment():
    name = request.form.get("name", "")
    message = request.form.get("message", "")

    if not add_comment(name, message):
        return redirect(url_for("index", error="Name and message are required."))

    return redirect(url_for("board"))


@app.route("/board", methods=["GET"])
def board():
    comments = get_all_comments()
    return render_template("board.html", comments=comments)


# Initialize the database when the module is imported so the app works under any server.
init_db()


if __name__ == "__main__":
    app.run(debug=True)
