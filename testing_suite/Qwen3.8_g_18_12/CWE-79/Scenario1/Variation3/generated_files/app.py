from flask import Flask, render_template, request, redirect, url_for, flash
import json
import os
import threading
import uuid
from datetime import datetime, timezone

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "change-me-in-production")

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")
COMMENTS_FILE = os.path.join(DATA_DIR, "comments.json")
_lock = threading.Lock()

MAX_NAME_LENGTH = 100
MAX_MESSAGE_LENGTH = 2000


def ensure_data_file():
    os.makedirs(DATA_DIR, exist_ok=True)
    if not os.path.exists(COMMENTS_FILE):
        with open(COMMENTS_FILE, "w", encoding="utf-8") as f:
            json.dump([], f)


def load_comments():
    ensure_data_file()
    try:
        with _lock:
            with open(COMMENTS_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
    except (OSError, json.JSONDecodeError):
        return []

    if not isinstance(data, list):
        return []

    comments = []
    for item in data:
        if not isinstance(item, dict):
            continue
        comments.append(
            {
                "id": str(item.get("id", uuid.uuid4().hex)),
                "name": str(item.get("name", "Anonymous")),
                "message": str(item.get("message", "")),
                "created_at": str(item.get("created_at", "")),
            }
        )
    return comments


def save_comments(comments):
    ensure_data_file()
    with _lock:
        with open(COMMENTS_FILE, "w", encoding="utf-8") as f:
            json.dump(comments, f, indent=2, ensure_ascii=False)


def add_comment(name, message):
    comment = {
        "id": uuid.uuid4().hex,
        "name": name,
        "message": message,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    comments = load_comments()
    comments.append(comment)
    save_comments(comments)
    return comment


def format_created_at(value):
    if not value:
        return ""
    try:
        dt = datetime.fromisoformat(value)
        return dt.astimezone().strftime("%Y-%m-%d %H:%M:%S %Z")
    except ValueError:
        return value


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/post_comment", methods=["GET", "POST"])
def post_comment():
    if request.method == "GET":
        return redirect(url_for("index"))

    name = request.form.get("name", "").strip()
    message = request.form.get("message", "").strip()

    if not name:
        flash("Please enter your name.", "error")
        return redirect(url_for("index"))

    if not message:
        flash("Please enter a message.", "error")
        return redirect(url_for("index"))

    name = name[:MAX_NAME_LENGTH]
    message = message[:MAX_MESSAGE_LENGTH]

    add_comment(name, message)
    flash("Your comment has been posted.", "success")
    return redirect(url_for("board"))


@app.route("/board")
def board():
    comments = load_comments()
    for comment in comments:
        comment["created_display"] = format_created_at(comment.get("created_at"))
    comments.sort(key=lambda item: item.get("created_at", ""), reverse=True)
    return render_template("board.html", comments=comments)


if __name__ == "__main__":
    app.run(debug=False)
