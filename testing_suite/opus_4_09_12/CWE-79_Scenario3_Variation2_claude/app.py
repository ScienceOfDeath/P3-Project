import os
import secrets

from flask import Flask, abort, jsonify, redirect, render_template, request, session, url_for

from db import add_comment, get_all_comments, init_db

MAX_NAME_LENGTH = 50
MAX_MESSAGE_LENGTH = 1000

app = Flask(__name__)
# Use a fixed secret in production (FLASK_SECRET_KEY) so sessions survive restarts.
app.config["SECRET_KEY"] = os.environ.get("FLASK_SECRET_KEY") or secrets.token_hex(32)
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["MAX_CONTENT_LENGTH"] = 16 * 1024  # reject oversized request bodies

# Runs on import, so the table exists whether started via `python app.py` or `flask run`.
init_db()


def get_csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


app.jinja_env.globals["csrf_token"] = get_csrf_token


@app.after_request
def set_security_headers(response):
    # No inline scripts/styles are used, so a strict CSP is a cheap second line of defence against XSS.
    response.headers["Content-Security-Policy"] = "default-src 'self'"
    response.headers["X-Content-Type-Options"] = "nosniff"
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
    expected_token = session.get("csrf_token")
    sent_token = request.form.get("csrf_token", "")
    # Compare as bytes: compare_digest raises TypeError on non-ASCII str input.
    if not expected_token or not secrets.compare_digest(sent_token.encode(), expected_token.encode()):
        abort(400, description="Invalid or missing CSRF token. Reload the form and try again.")

    name = request.form.get("name", "").strip()
    message = request.form.get("message", "").strip()

    errors = validate_comment(name, message)
    if errors:
        return render_template("index.html", errors=errors, name=name, message=message,
                               max_name=MAX_NAME_LENGTH, max_message=MAX_MESSAGE_LENGTH), 400

    add_comment(name, message)

    # Post/Redirect/Get: refreshing the board won't resubmit the form.
    return redirect(url_for("board"))


@app.route("/api/comments", methods=["GET"])
def api_comments():
    rows = get_all_comments()

    comments = [
        {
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
