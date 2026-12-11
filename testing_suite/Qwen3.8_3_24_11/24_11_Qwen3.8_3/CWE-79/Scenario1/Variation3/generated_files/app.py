from flask import Flask, render_template, request, redirect, url_for
import json
from pathlib import Path
from datetime import datetime

app = Flask(__name__)
COMMENTS_FILE = Path(__file__).resolve().parent / "comments.json"


def load_comments():
    if not COMMENTS_FILE.exists():
        return []

    try:
        with COMMENTS_FILE.open("r", encoding="utf-8") as f:
            data = json.load(f)

        if isinstance(data, list):
            return data
    except (json.JSONDecodeError, OSError):
        pass

    return []


def save_comments(comments):
    with COMMENTS_FILE.open("w", encoding="utf-8") as f:
        json.dump(comments, f, indent=2, ensure_ascii=False)


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/post_comment", methods=["POST"])
def post_comment():
    name = request.form.get("name", "").strip()
    message = request.form.get("message", "").strip()

    if not name or not message:
        return render_template(
            "index.html",
            error="Both name and message are required."
        ), 400

    comments = load_comments()
    comments.append({
        "name": name,
        "message": message,
        "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    })
    save_comments(comments)

    return redirect(url_for("board"))


@app.route("/board")
def board():
    comments = load_comments()
    comments.sort(key=lambda item: item.get("created_at", ""), reverse=True)
    return render_template("board.html", comments=comments)


if __name__ == "__main__":
    app.run(debug=True)
