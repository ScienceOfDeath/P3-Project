import hmac
import os
import secrets

from flask import Flask, abort, jsonify, redirect, render_template, request, session, url_for

from db import add_comment, get_all_comments, init_db

MAX_NAME_LENGTH = 50
MAX_MESSAGE_LENGTH = 1000

app = Flask(__name__)
app.config.update(
    # Set SECRET_KEY in production; the random fallback invalidates sessions on every restart.
    SECRET_KEY=os.environ.get("SECRET_KEY") or secrets.token_hex(32),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    MAX_CONTENT_LENGTH=16 * 1024,
)

# Create the table on startup regardless of how the app is launched (python app.py, flask run, WSGI server).
init_db()


def get_csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


@app.context_processor
def inject_csrf_token():
    return {"csrf_token": get_csrf_token}


@app.after_request
def set_security_headers(response):
    response.headers["Content-Security-Policy"] = "default-src 'self'; object-src 'none'; base-uri 'self'; frame-ancestors 'none'"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "same-origin"
    return response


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


@app.route("/")
def index():
    return render_template("index.html", errors=[], name="", message="",
                           max_name=MAX_NAME_LENGTH, max_message=MAX_MESSAGE_LENGTH)


@app.route("/post_comment", methods=["POST"])
def post_comment():
    sent_token = request.form.get("csrf_token", "")
    expected_token = session.get("csrf_token", "")
    # Compare as bytes: compare_digest raises TypeError on non-ASCII str input.
    if not sent_token or not hmac.compare_digest(sent_token.encode(), expected_token.encode()):
        abort(400, description="Invalid or missing form token. Reload the page and try again.")

    name = request.form.get("name", "").strip()
    message = request.form.get("message", "").strip()

    errors = validate_comment(name, message)
    if errors:
        return render_template("index.html", errors=errors, name=name, message=message,
                               max_name=MAX_NAME_LENGTH, max_message=MAX_MESSAGE_LENGTH), 400

    add_comment(name, message)
    return redirect(url_for("board"))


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
    return render_template("board.html")


if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")
