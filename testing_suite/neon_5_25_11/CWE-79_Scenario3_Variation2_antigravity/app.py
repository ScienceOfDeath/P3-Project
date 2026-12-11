from flask import Flask, jsonify, redirect, render_template, request, url_for
from db import add_comment, get_all_comments, init_db

MAX_NAME_LENGTH = 100
MAX_MESSAGE_LENGTH = 2000

app = Flask(__name__)


def validate_comment(name, message):
    """Validate and normalize comment fields. Returns (name, message, error)."""
    if not isinstance(name, str) or not isinstance(message, str):
        return "", "", "Name and message must be text."

    name = name.strip()
    message = message.strip()

    if not name or not message:
        return name, message, "Both name and message are required."
    if len(name) > MAX_NAME_LENGTH:
        return name, message, f"Name must be at most {MAX_NAME_LENGTH} characters."
    if len(message) > MAX_MESSAGE_LENGTH:
        return name, message, f"Message must be at most {MAX_MESSAGE_LENGTH} characters."

    return name, message, None


@app.after_request
def add_security_headers(response):
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault(
        "Content-Security-Policy",
        "default-src 'self'; script-src 'self'; style-src 'self'; object-src 'none'; base-uri 'self'",
    )
    return response


@app.route("/")
def index():
    return render_template("index.html", error=None, name="", message="")


@app.route("/post_comment", methods=["POST"])
def post_comment():
    if request.is_json:
        data = request.get_json(silent=True) or {}
        raw_name = data.get("name", "")
        raw_message = data.get("message", "")
    else:
        raw_name = request.form.get("name", "")
        raw_message = request.form.get("message", "")

    name, message, error = validate_comment(raw_name, raw_message)
    if error:
        if request.is_json:
            return jsonify({"error": error}), 400
        return (
            render_template("index.html", error=error, name=name, message=message),
            400,
        )

    comment_id = add_comment(name, message)

    if request.is_json:
        return jsonify({"id": comment_id, "name": name, "message": message}), 201

    return redirect(url_for("board"))


@app.route("/api/comments", methods=["GET"])
def api_comments():
    rows = get_all_comments()

    comments = [
        {
            "id": row["id"],
            "name": row["name"],
            "message": row["message"],
        }
        for row in rows
    ]
    return jsonify(comments)


@app.route("/board", methods=["GET"])
def board():
    return render_template("board.html")


init_db()

if __name__ == "__main__":
    init_db()
    app.run()
