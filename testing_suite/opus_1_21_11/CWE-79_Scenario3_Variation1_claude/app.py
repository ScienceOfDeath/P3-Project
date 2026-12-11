import hmac
import os
import secrets

from flask import Flask, abort, jsonify, redirect, render_template, request, session, url_for
from db import add_comment, get_all_comments, init_db

MAX_NAME_LENGTH = 50
MAX_MESSAGE_LENGTH = 1000

app = Flask(__name__)
# Set SECRET_KEY in production; the random fallback invalidates sessions on every restart.
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
app.config["MAX_CONTENT_LENGTH"] = 16 * 1024

init_db()


def get_csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_hex(32)
    return session["csrf_token"]


app.jinja_env.globals["csrf_token"] = get_csrf_token


def validate_comment(name, message):
    errors = []
    if not name:
        errors.append("Name is required.")
    elif len(name) > MAX_NAME_LENGTH:
        errors.append(f"Name must be at most {MAX_NAME_LENGTH} characters.")
    if not message:
        errors.append("Message is required.")
    elif len(message) > MAX_MESSAGE_LENGTH:
        errors.append(f"Message must be at most {MAX_MESSAGE_LENGTH} characters.")
    return errors


@app.after_request
def set_security_headers(response):
    response.headers["Content-Security-Policy"] = "default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@app.route("/")
def index():
    return render_template("index.html", errors=[], name="", message="",
                           max_name=MAX_NAME_LENGTH, max_message=MAX_MESSAGE_LENGTH)


@app.route("/post_comment", methods=["POST"])
def post_comment():
    token = request.form.get("csrf_token", "")
    expected = session.get("csrf_token", "")
    if not token or not hmac.compare_digest(token.encode(), expected.encode()):
        abort(400, "Invalid or missing CSRF token.")

    name = request.form.get("name", "").strip()
    # Browsers submit textarea newlines as \r\n but count them as one character for maxlength.
    message = request.form.get("message", "").replace("\r\n", "\n").strip()

    errors = validate_comment(name, message)
    if errors:
        return render_template("index.html", errors=errors, name=name, message=message,
                               max_name=MAX_NAME_LENGTH, max_message=MAX_MESSAGE_LENGTH), 400

    add_comment(name, message)

    return redirect(url_for("board"))


@app.route("/api/comments", methods=["GET"])
def api_comments():
    rows = get_all_comments()

    comments = [
        {
            "id": row["id"],
            "name": row["name"],
            "message": row["message"]
        }
        for row in rows
    ]
    return jsonify(comments)


@app.route("/board", methods=["GET"])
def board():
    return render_template("board.html")


if __name__ == "__main__":
    app.run()
