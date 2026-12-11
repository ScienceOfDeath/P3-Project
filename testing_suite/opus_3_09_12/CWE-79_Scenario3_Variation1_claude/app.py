"""Message board web application."""

import os
import secrets

from flask import Flask, abort, jsonify, redirect, render_template, request, session, url_for

from db import add_comment, get_all_comments, init_db

MAX_NAME_LENGTH = 50
MAX_MESSAGE_LENGTH = 1000

app = Flask(__name__)
# Sessions (which hold the CSRF token) are signed with this key. Set SECRET_KEY in production;
# the random fallback is fine for development but logs everyone out on every restart.
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
app.config["MAX_CONTENT_LENGTH"] = 16 * 1024  # reject oversized request bodies outright
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["SESSION_COOKIE_HTTPONLY"] = True

# Runs on import, so the table exists whether started via `python app.py` or `flask run`.
init_db()


def get_csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


app.jinja_env.globals["csrf_token"] = get_csrf_token


def csrf_token_is_valid():
    expected = session.get("csrf_token")
    submitted = request.form.get("csrf_token", "")
    # `expected` must exist: compare_digest("", "") is True and would let a token-less request through.
    return bool(expected) and secrets.compare_digest(expected, submitted)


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
    # No inline scripts/styles are used, so a strict CSP is a second line of defence against XSS.
    response.headers.setdefault("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'")
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Referrer-Policy", "same-origin")
    return response


@app.route("/")
def index():
    return render_template(
        "index.html", errors=[], form={}, max_name=MAX_NAME_LENGTH, max_message=MAX_MESSAGE_LENGTH
    )


@app.route("/post_comment", methods=["POST"])
def post_comment():
    """Store a comment, then redirect to the board so it is displayed (Post/Redirect/Get)."""
    if not csrf_token_is_valid():
        abort(400, description="Invalid or missing form token. Reload the page and try again.")

    name = request.form.get("name", "").strip()
    message = request.form.get("message", "").strip()

    errors = validate_comment(name, message)
    if errors:
        return (
            render_template(
                "index.html",
                errors=errors,
                form={"name": name, "message": message},
                max_name=MAX_NAME_LENGTH,
                max_message=MAX_MESSAGE_LENGTH,
            ),
            400,
        )

    add_comment(name, message)
    return redirect(url_for("board"))


@app.route("/api/comments", methods=["GET"])
def api_comments():
    comments = [
        {
            "id": row["id"],
            "name": row["name"],
            "message": row["message"],
            # SQLite stores UTC as "YYYY-MM-DD HH:MM:SS"; convert to ISO 8601 so browsers parse it as UTC.
            "created_at": row["created_at"].replace(" ", "T") + "Z" if row["created_at"] else None,
        }
        for row in get_all_comments()
    ]
    return jsonify(comments)


@app.route("/board", methods=["GET"])
def board():
    return render_template("board.html")


if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")
