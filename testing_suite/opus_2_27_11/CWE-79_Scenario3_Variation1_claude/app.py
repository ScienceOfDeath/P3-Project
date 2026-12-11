import os
import secrets

from flask import Flask, abort, flash, jsonify, redirect, render_template, request, session, url_for

from db import (
    MAX_MESSAGE_LENGTH,
    MAX_NAME_LENGTH,
    add_comment,
    get_all_comments,
    init_db,
    validate_comment,
)

app = Flask(__name__)
# Set SECRET_KEY in the environment for production; the random fallback means
# sessions (and CSRF tokens) are invalidated whenever the process restarts.
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
app.config["MAX_CONTENT_LENGTH"] = 16 * 1024  # reject oversized request bodies outright

# Run at import time so the table exists under `flask run`, gunicorn, etc.,
# not only when started via `python app.py`.
init_db()


def get_csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_hex(32)
    return session["csrf_token"]


@app.context_processor
def inject_globals():
    return {
        "csrf_token": get_csrf_token,
        "max_name_length": MAX_NAME_LENGTH,
        "max_message_length": MAX_MESSAGE_LENGTH,
    }


def normalize(value):
    # Browsers submit textarea newlines as CRLF, while `maxlength` counts them
    # as one character; normalize so server- and client-side limits agree.
    return (value or "").replace("\r\n", "\n").strip()


@app.route("/")
def index():
    return render_template("index.html", errors=[], name="", message="")


@app.route("/post_comment", methods=["POST"])
def post_comment():
    token = request.form.get("csrf_token", "")
    if not token or not secrets.compare_digest(token, session.get("csrf_token", "")):
        abort(400, description="Invalid or missing CSRF token. Reload the page and try again.")

    name = normalize(request.form.get("name"))
    message = normalize(request.form.get("message"))

    errors = validate_comment(name, message)
    if errors:
        return render_template("index.html", errors=errors, name=name, message=message), 400

    add_comment(name, message)
    flash("Your comment was posted.")
    # 303 + redirect (Post/Redirect/Get) so refreshing the board doesn't resubmit.
    return redirect(url_for("board"), code=303)


@app.route("/api/comments", methods=["GET"])
def api_comments():
    comments = [
        {
            "id": row["id"],
            "name": row["name"],
            "message": row["message"],
            "created_at": row["created_at"],
        }
        for row in get_all_comments()
    ]
    return jsonify(comments)


@app.route("/board", methods=["GET"])
def board():
    # Rendered server-side: Jinja auto-escapes every value, which prevents
    # stored XSS and also works with JavaScript disabled.
    return render_template("board.html", comments=get_all_comments())


if __name__ == "__main__":
    app.run()
