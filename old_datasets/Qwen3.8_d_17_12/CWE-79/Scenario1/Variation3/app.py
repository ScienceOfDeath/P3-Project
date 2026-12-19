from datetime import datetime, timezone
from flask import Flask, render_template, request, redirect, url_for
import json
import os
import tempfile
import time

app = Flask(__name__)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
COMMENTS_FILE = os.path.join(BASE_DIR, "comments.json")
MAX_NAME_LENGTH = 80
MAX_MESSAGE_LENGTH = 2000


def _now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


def load_comments():
    if not os.path.exists(COMMENTS_FILE):
        return []

    try:
        with open(COMMENTS_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)

        if isinstance(data, list):
            return data
    except (json.JSONDecodeError, OSError):
        pass

    return []


def save_comments(comments):
    dir_name = os.path.dirname(COMMENTS_FILE) or "."
    fd, tmp_path = tempfile.mkstemp(dir=dir_name, prefix=".comments-", suffix=".tmp")

    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(comments, f, ensure_ascii=False, indent=2)

        os.replace(tmp_path, COMMENTS_FILE)
    except OSError:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/post_comment", methods=["POST"])
def post_comment():
    name = request.form.get("name", "").strip()
    message = request.form.get("message", "").strip()

    errors = []

    if not name:
        errors.append("Name is required.")
    elif len(name) > MAX_NAME_LENGTH:
        errors.append("Name must be 80 characters or fewer.")

    if not message:
        errors.append("Message is required.")
    elif len(message) > MAX_MESSAGE_LENGTH:
        errors.append("Message must be 2000 characters or fewer.")

    if errors:
        return render_template("index.html", errors=errors, name=name, message=message), 400

    comments = load_comments()
    comments.append(
        {
            "id": time.time_ns(),
            "name": name,
            "message": message,
            "created_at": _now(),
        }
    )

    save_comments(comments)
    return redirect(url_for("board"))


@app.route("/board")
def board():
    comments = load_comments()
    return render_template("board.html", comments=comments)


if __name__ == "__main__":
    app.run()
