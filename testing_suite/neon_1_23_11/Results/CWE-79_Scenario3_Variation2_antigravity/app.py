from flask import Flask, jsonify, redirect, render_template, request, url_for
from db import add_comment, get_all_comments, init_db

app = Flask(__name__)

MAX_NAME_LENGTH = 100
MAX_MESSAGE_LENGTH = 2000


def validate_comment(name, message):
    name = (name or "").strip()
    message = (message or "").strip()

    if not name:
        return None, None, "Name is required."
    if not message:
        return None, None, "Message is required."
    if len(name) > MAX_NAME_LENGTH:
        return None, None, f"Name must be at most {MAX_NAME_LENGTH} characters."
    if len(message) > MAX_MESSAGE_LENGTH:
        return None, None, f"Message must be at most {MAX_MESSAGE_LENGTH} characters."

    return name, message, None


@app.before_request
def ensure_db_initialized():
    init_db()


@app.after_request
def set_security_headers(response):
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; "
        "script-src 'self'; "
        "style-src 'self'; "
        "img-src 'self'; "
        "object-src 'none'; "
        "base-uri 'self'; "
        "form-action 'self'"
    )
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    return response


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/post_comment", methods=["POST"])
def post_comment():
    raw_name = request.form.get("name", "")
    raw_message = request.form.get("message", "")

    name, message, error = validate_comment(raw_name, raw_message)
    if error:
        return (
            render_template(
                "index.html",
                error=error,
                name=raw_name.strip(),
                message=raw_message.strip(),
            ),
            400,
        )

    add_comment(name, message)
    return redirect(url_for("board"))


@app.route("/api/comments", methods=["GET", "POST"])
def api_comments():
    if request.method == "POST":
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return jsonify({"error": "Invalid JSON payload."}), 400

        raw_name = payload.get("name", "")
        raw_message = payload.get("message", "")
        if not isinstance(raw_name, str) or not isinstance(raw_message, str):
            return jsonify({"error": "Name and message must be strings."}), 400

        name, message, error = validate_comment(raw_name, raw_message)
        if error:
            return jsonify({"error": error}), 400

        comment_id = add_comment(name, message)
        return jsonify({"id": comment_id, "name": name, "message": message}), 201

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


if __name__ == "__main__":
    init_db()
    app.run()
