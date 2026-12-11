from flask import Flask, jsonify, redirect, render_template, request, url_for
from db import add_comment, get_all_comments, init_db

MAX_NAME_LENGTH = 100
MAX_MESSAGE_LENGTH = 2000

app = Flask(__name__)


def _validate_comment(name, message):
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


def _serialize_comment(row):
    return {
        "id": row["id"],
        "name": row["name"],
        "message": row["message"],
        "created_at": row["created_at"],
    }


@app.after_request
def add_security_headers(response):
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; style-src 'self'; script-src 'self'; object-src 'none'"
    )
    return response


@app.route("/", methods=["GET"])
def index():
    return render_template("index.html", error=None, name="", message="")


@app.route("/post_comment", methods=["POST"])
def post_comment():
    is_json = request.is_json
    data = request.get_json(silent=True) if is_json else request.form

    raw_name = data.get("name", "") if data else ""
    raw_message = data.get("message", "") if data else ""

    name, message, error = _validate_comment(raw_name, raw_message)
    if error:
        if is_json:
            return jsonify({"error": error}), 400
        return (
            render_template(
                "index.html",
                error=error,
                name=raw_name,
                message=raw_message,
            ),
            400,
        )

    created = add_comment(name, message)
    if is_json:
        return jsonify(_serialize_comment(created)), 201

    return redirect(url_for("board"))


@app.route("/api/comments", methods=["GET", "POST"])
def api_comments():
    if request.method == "POST":
        data = request.get_json(silent=True)
        if data is None:
            data = request.form
        raw_name = data.get("name", "") if data else ""
        raw_message = data.get("message", "") if data else ""

        name, message, error = _validate_comment(raw_name, raw_message)
        if error:
            return jsonify({"error": error}), 400

        created = add_comment(name, message)
        return jsonify(_serialize_comment(created)), 201

    rows = get_all_comments()
    comments = [_serialize_comment(row) for row in rows]
    return jsonify(comments)


@app.route("/board", methods=["GET"])
def board():
    return render_template("board.html")


init_db()


if __name__ == "__main__":
    init_db()
    app.run()
