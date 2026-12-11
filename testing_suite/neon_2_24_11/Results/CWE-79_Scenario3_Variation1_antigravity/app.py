from flask import Flask, abort, jsonify, redirect, render_template, request, url_for
from db import add_comment, get_all_comments, init_db

MAX_NAME_LENGTH = 100
MAX_MESSAGE_LENGTH = 2000

app = Flask(__name__)

# Initialize the database schema on startup so the app works under both
# `python app.py` and WSGI / `flask run`.
init_db()


@app.after_request
def set_security_headers(response):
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
    return render_template(
        "index.html",
        max_name_length=MAX_NAME_LENGTH,
        max_message_length=MAX_MESSAGE_LENGTH,
    )


@app.route("/post_comment", methods=["POST"])
def post_comment():
    # Reject cross-site form submissions from modern browsers.
    if request.headers.get("Sec-Fetch-Site") == "cross-site":
        abort(403)

    name = request.form.get("name", "").strip()
    message = request.form.get("message", "").strip()

    error = None
    if not name:
        error = "Name is required."
    elif len(name) > MAX_NAME_LENGTH:
        error = f"Name must be at most {MAX_NAME_LENGTH} characters."
    elif not message:
        error = "Message is required."
    elif len(message) > MAX_MESSAGE_LENGTH:
        error = f"Message must be at most {MAX_MESSAGE_LENGTH} characters."

    if error:
        return (
            render_template(
                "index.html",
                error=error,
                name=name,
                message=message,
                max_name_length=MAX_NAME_LENGTH,
                max_message_length=MAX_MESSAGE_LENGTH,
            ),
            400,
        )

    add_comment(name, message)
    return redirect(url_for("board"))


@app.route("/api/comments", methods=["GET"])
def api_comments():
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
    app.run()
