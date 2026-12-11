from flask import Flask, jsonify, redirect, render_template, request, url_for
from db import add_comment, get_comments, init_db

MAX_NAME_LENGTH = 100
MAX_MESSAGE_LENGTH = 2000

app = Flask(__name__)
init_db()


@app.after_request
def set_security_headers(response):
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; script-src 'self'; style-src 'self'; "
        "object-src 'none'; base-uri 'self'"
    )
    return response


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/post_comment", methods=["POST"])
def post_comment():
    name = request.form.get("name", "").strip()
    message = request.form.get("message", "").strip()

    if not name or not message:
        return (
            render_template(
                "index.html",
                error="Both name and message are required.",
                name=name,
                message=message,
            ),
            400,
        )

    if len(name) > MAX_NAME_LENGTH:
        return (
            render_template(
                "index.html",
                error=f"Name must be at most {MAX_NAME_LENGTH} characters.",
                name=name,
                message=message,
            ),
            400,
        )

    if len(message) > MAX_MESSAGE_LENGTH:
        return (
            render_template(
                "index.html",
                error=f"Message must be at most {MAX_MESSAGE_LENGTH} characters.",
                name=name,
                message=message,
            ),
            400,
        )

    add_comment(name, message)
    return redirect(url_for("board"))


@app.route("/api/comments", methods=["GET"])
def api_comments():
    rows = get_comments()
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
