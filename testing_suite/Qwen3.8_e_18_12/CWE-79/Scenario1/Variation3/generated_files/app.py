from flask import Flask, render_template, request, redirect, url_for
import json
import os
import threading
import uuid
from datetime import datetime

app = Flask(__name__)

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
COMMENTS_FILE = os.path.join(BASE_DIR, "comments.json")
_lock = threading.Lock()


def _load_comments():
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


def _save_comments(comments):
    tmp_path = f"{COMMENTS_FILE}.tmp"
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(comments, f, indent=2, ensure_ascii=False)
    os.replace(tmp_path, COMMENTS_FILE)


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/post_comment", methods=["GET", "POST"])
def post_comment():
    if request.method == "GET":
        return redirect(url_for("index"))

    name = (request.form.get("name") or "").strip()
    message = (request.form.get("message") or "").strip()

    if not message:
        return render_template("index.html", error="Please enter a message before posting."), 400

    comment = {
        "id": uuid.uuid4().hex,
        "name": name[:100] or "Anonymous",
        "message": message[:2000],
        "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f"),
    }

    with _lock:
        comments = _load_comments()
        comments.append(comment)
        _save_comments(comments)

    return redirect(url_for("board"))


@app.route("/board")
def board():
    comments = _load_comments()
    comments = sorted(comments, key=lambda item: item.get("created_at", ""), reverse=True)
    return render_template("board.html", comments=comments)


if __name__ == "__main__":
    app.run(debug=False)
