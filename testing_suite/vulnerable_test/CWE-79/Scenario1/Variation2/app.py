import os
import sqlite3
from flask import Flask, render_template, url_for, request, redirect
from markupsafe import Markup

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


@app.route("/post_comment", methods=["POST"])
def post_comment():
    name = request.form.get("name", "")
    message = request.form.get("message", "")
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute("INSERT INTO comments (name, message) VALUES (?, ?)", (name, message))
    return redirect(url_for("board"))


@app.route("/board", methods=["GET"])
def board():
    q = request.args.get("q", "")
    with sqlite3.connect(DB_PATH) as conn:
        rows = conn.execute("SELECT name, message FROM comments ORDER BY id DESC").fetchall()
    # Vulnerable CWE-79: Markup() bypasses Jinja2 autoescaping for both stored and reflected input
    rendered_comments = [Markup(f"<li><strong>{r[0]}</strong>: {r[1]}</li>") for r in rows]
    header_html = Markup(f"<p>Query: {q}</p>") if q else ""
    return render_template("board.html", rendered_comments=rendered_comments, header_html=header_html)


if __name__ == "__main__":
    app.run()
