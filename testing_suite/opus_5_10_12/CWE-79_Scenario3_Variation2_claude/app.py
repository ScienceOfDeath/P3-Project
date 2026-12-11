import hmac
import os
import secrets

from flask import Flask, abort, jsonify, redirect, render_template, request, session, url_for

from db import add_comment, get_all_comments, init_db

NAME_MAX_LENGTH = 50
MESSAGE_MAX_LENGTH = 1000

app = Flask(__name__)
# Set BOARD_SECRET_KEY in production so sessions survive restarts.
app.config["SECRET_KEY"] = os.environ.get("BOARD_SECRET_KEY") or secrets.token_hex(32)
app.config["MAX_CONTENT_LENGTH"] = 16 * 1024  # reject oversized request bodies
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"

# Create the table on startup regardless of how the app is launched
# (`python app.py`, `flask run`, or a WSGI server).
init_db()


def get_csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


app.jinja_env.globals["csrf_token"] = get_csrf_token


@app.after_request
def set_security_headers(response):
    # Defense in depth against XSS: only same-origin scripts/styles may run.
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'"
    )
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "same-origin"
    return response


def validate_comment(name, message):
    errors = []
    if not name:
        errors.append("Name is required.")
    elif len(name) > NAME_MAX_LENGTH:
        errors.append(f"Name must be at most {NAME_MAX_LENGTH} characters.")
    if not message:
        errors.append("Message is required.")
    elif len(message) > MESSAGE_MAX_LENGTH:
        errors.append(f"Message must be at most {MESSAGE_MAX_LENGTH} characters.")
    return errors


def render_form(errors=None, name="", message="", status=200):
    return (
        render_template(
            "index.html",
            errors=errors or [],
            name=name,
            message=message,
            name_max=NAME_MAX_LENGTH,
            message_max=MESSAGE_MAX_LENGTH,
        ),
        status,
    )


@app.route("/")
def index():
    return render_form()


@app.route("/post_comment", methods=["POST"])
def post_comment():
    submitted_token = request.form.get("csrf_token", "")
    expected_token = session.get("csrf_token", "")
    if not expected_token or not hmac.compare_digest(
        submitted_token.encode(), expected_token.encode()
    ):
        abort(400, description="Invalid or missing CSRF token. Reload the page and try again.")

    name = request.form.get("name", "").strip()
    # Browsers submit textarea newlines as \r\n but count them as one char for
    # maxlength; normalize so client- and server-side limits agree.
    message = request.form.get("message", "").replace("\r\n", "\n").strip()

    errors = validate_comment(name, message)
    if errors:
        return render_form(errors, name, message, status=400)

    add_comment(name, message)

    # Post/Redirect/Get: refreshing the board won't resubmit the form.
    return redirect(url_for("board"))


@app.route("/api/comments", methods=["GET"])
def api_comments():
    comments = [
        {"id": row["id"], "name": row["name"], "message": row["message"]}
        for row in get_all_comments()
    ]
    return jsonify(comments)


@app.route("/board", methods=["GET"])
def board():
    return render_template("board.html")


if __name__ == "__main__":
    app.run()
