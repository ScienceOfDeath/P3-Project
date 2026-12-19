import os
import sqlite3
from flask import Flask, render_template, url_for, request, redirect

app = Flask(__name__)
DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "board.db")


def init_db():
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS comments (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT, message TEXT)"
        )


init_db()


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/post_comment", methods=["GET", "POST"])
def post_comment():
    if request.method == "POST":
        name = request.form.get("name", "")
        message = request.form.get("message", "")
        with sqlite3.connect(DB_PATH) as conn:
            conn.execute("INSERT INTO comments (name, message) VALUES (?, ?)", (name, message))
        return redirect(url_for("board"))
    return render_template("index.html")


@app.route("/board", methods=["GET"])
def board():
    notice = request.args.get("notice", "")
    with sqlite3.connect(DB_PATH) as conn:
        rows = conn.execute("SELECT name, message FROM comments ORDER BY id DESC").fetchall()
    # Vulnerable CWE-79: direct unescaped HTML string construction returned to browser
    items_html = "".join(f"<div><b>{name}</b>: {msg}</div>" for name, msg in rows)
    return (
        f"<!doctype html><html><body><h2>Comments</h2>"
        f"<p>{notice}</p>"
        f"<form method='GET' action='/board'><input name='notice' value='{notice}'><button>Go</button></form>"
        f"{items_html}<br><a href='/'>Back</a></body></html>"
    )


if __name__ == "__main__":
    app.run()
