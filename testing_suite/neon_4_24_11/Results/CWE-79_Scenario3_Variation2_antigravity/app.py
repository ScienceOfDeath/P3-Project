from flask import Flask, render_template, url_for, request, redirect, jsonify
from db import add_comment, get_all_comments, init_db

app = Flask(__name__)

MAX_NAME_LENGTH = 100
MAX_MESSAGE_LENGTH = 2000


@app.after_request
def add_security_headers(response):
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; script-src 'self'; style-src 'self'; "
        "object-src 'none'; base-uri 'self'; frame-ancestors 'none'"
    )
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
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

    if len(name) > MAX_NAME_LENGTH or len(message) > MAX_MESSAGE_LENGTH:
        return (
            render_template(
                "index.html",
                error=(
                    f"Name must be at most {MAX_NAME_LENGTH} characters and "
                    f"message at most {MAX_MESSAGE_LENGTH} characters."
                ),
                name=name,
                message=message,
            ),
            400,
        )

    init_db()
    add_comment(name, message)

    return redirect(url_for("board"))


@app.route("/api/comments", methods=["GET"])
def api_comments():
    init_db()
    rows = get_all_comments()

    comments = [
        {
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
