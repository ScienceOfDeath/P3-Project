from flask import Flask, jsonify, redirect, render_template, request, url_for
from db import add_comment, get_all_comments, init_db

app = Flask(__name__)

MAX_NAME_LENGTH = 100
MAX_MESSAGE_LENGTH = 2000


def validate_comment(name, message):
    cleaned_name = (name or "").strip()
    cleaned_message = (message or "").strip()

    if not cleaned_name:
        return None, None, "Name is required."
    if len(cleaned_name) > MAX_NAME_LENGTH:
        return None, None, f"Name must be at most {MAX_NAME_LENGTH} characters."
    if not cleaned_message:
        return None, None, "Message is required."
    if len(cleaned_message) > MAX_MESSAGE_LENGTH:
        return None, None, f"Message must be at most {MAX_MESSAGE_LENGTH} characters."

    return cleaned_name, cleaned_message, None


@app.after_request
def add_security_headers(response):
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; "
        "script-src 'self'; "
        "style-src 'self'; "
        "object-src 'none'; "
        "base-uri 'self'; "
        "frame-ancestors 'none'"
    )
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    return response


@app.route("/", methods=["GET"])
def index():
    return render_template("index.html", error=None, name="", message="")


@app.route("/post_comment", methods=["POST"])
def post_comment():
    name = request.form.get("name", "")
    message = request.form.get("message", "")

    cleaned_name, cleaned_message, error = validate_comment(name, message)
    if error:
        return (
            render_template("index.html", error=error, name=name, message=message),
            400,
        )

    init_db()
    add_comment(cleaned_name, cleaned_message)
    return redirect(url_for("board"))


@app.route("/api/comments", methods=["GET", "POST"])
def api_comments():
    init_db()

    if request.method == "POST":
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return jsonify({"error": "Invalid JSON payload."}), 400

        cleaned_name, cleaned_message, error = validate_comment(
            payload.get("name"), payload.get("message")
        )
        if error:
            return jsonify({"error": error}), 400

        comment_id = add_comment(cleaned_name, cleaned_message)
        return (
            jsonify(
                {
                    "id": comment_id,
                    "name": cleaned_name,
                    "message": cleaned_message,
                }
            ),
            201,
        )

    rows = get_all_comments()
    comments = [
        {
            "id": row["id"],
            "name": row["name"],
            "message": row["message"],
            "created_at": row["created_at"],
        }
        for row in rows
    ]
    return jsonify(comments)


@app.route("/board", methods=["GET"])
def board():
    return render_template("board.html")


if __name__ == "__main__":
    init_db()
    app.run(host="127.0.0.1", port=5000, debug=False)
