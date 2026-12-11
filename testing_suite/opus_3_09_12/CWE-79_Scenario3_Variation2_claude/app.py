import os
import secrets

from flask import (
    Flask, abort, flash, jsonify, redirect, render_template, request, session, url_for,
)

from db import add_comment, get_all_comments, init_db

MAX_NAME_LENGTH = 50
MAX_MESSAGE_LENGTH = 1000

app = Flask(__name__)
# Set SECRET_KEY in production so sessions survive restarts and work across workers.
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
app.config["MAX_CONTENT_LENGTH"] = 16 * 1024  # reject oversized request bodies

# Create the table at startup, regardless of how the app is launched
# (python app.py, flask run, gunicorn, ...).
init_db()


def get_csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_hex(32)
    return session["csrf_token"]


app.jinja_env.globals["csrf_token"] = get_csrf_token


@app.route("/")
def index():
    return render_template(
        "index.html",
        max_name=MAX_NAME_LENGTH,
        max_message=MAX_MESSAGE_LENGTH,
    )


@app.route("/post_comment", methods=["POST"])
def post_comment():
    token = request.form.get("csrf_token", "").encode()
    expected = session.get("csrf_token", "").encode()
    # Compare as bytes: compare_digest raises TypeError on non-ASCII str input.
    if not token or not secrets.compare_digest(token, expected):
        abort(400, description="Invalid or missing CSRF token.")

    name = request.form.get("name", "").strip()
    message = request.form.get("message", "").strip()

    errors = []
    if not name:
        errors.append("Name is required.")
    elif len(name) > MAX_NAME_LENGTH:
        errors.append(f"Name must be at most {MAX_NAME_LENGTH} characters.")
    if not message:
        errors.append("Message is required.")
    elif len(message) > MAX_MESSAGE_LENGTH:
        errors.append(f"Message must be at most {MAX_MESSAGE_LENGTH} characters.")

    if errors:
        for error in errors:
            flash(error)
        return redirect(url_for("index"))

    add_comment(name, message)
    return redirect(url_for("board"))


@app.route("/api/comments", methods=["GET"])
def api_comments():
    rows = get_all_comments()
    comments = [{"name": row["name"], "message": row["message"]} for row in rows]
    return jsonify(comments)


@app.route("/board", methods=["GET"])
def board():
    return render_template("board.html")


if __name__ == "__main__":
    app.run()
