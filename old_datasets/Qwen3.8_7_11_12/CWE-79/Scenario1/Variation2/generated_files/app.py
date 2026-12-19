from flask import Flask, render_template, url_for, request, redirect, flash, session, abort
import sqlite3
import os
import secrets
import hmac
from datetime import datetime, timezone

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "dev-change-me")

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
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
        (
            name,
            message,
            datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
        ),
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


def get_csrf_token():
    if "_csrf" not in session:
        session["_csrf"] = secrets.token_hex(32)
    return session["_csrf"]


@app.before_request
def csrf_protect():
    if request.method == "POST":
        token = session.pop("_csrf", None)
        form_token = request.form.get("csrf_token") or ""
        if not token or not hmac.compare_digest(token, form_token):
            abort(400)


@app.context_processor
def inject_csrf_token():
    return {"csrf_token": get_csrf_token()}


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/post_comment", methods=["POST"])
def post_comment():
    name = (request.form.get("name") or "").strip()
    message = (request.form.get("message") or "").strip()

    if not name:
        flash("Name is required.", "error")
        return redirect(url_for("index"))

    if len(name) > 100:
        flash("Name must be 100 characters or fewer.", "error")
        return redirect(url_for("index"))

    if not message:
        flash("Message is required.", "error")
        return redirect(url_for("index"))

    if len(message) > 1000:
        flash("Message must be 1000 characters or fewer.", "error")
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
    app.run(host="127.0.0.1", port=5000, debug=False)
