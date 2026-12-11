import hmac
import os
import re
import secrets

from flask import Flask, abort, jsonify, redirect, render_template, request, session, url_for

import db

MAX_NAME_LENGTH = 50
MAX_MESSAGE_LENGTH = 1000
MAX_COMMENTS_SHOWN = 100

# Control characters are rejected; the message may still contain newlines and tabs.
_NAME_FORBIDDEN = re.compile(r"[\x00-\x1f\x7f]")
_MESSAGE_FORBIDDEN = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")

app = Flask(__name__)

secret_key = os.environ.get("SECRET_KEY")
if not secret_key:
    # Fine for local use; sessions (and CSRF tokens) reset on every restart.
    secret_key = secrets.token_hex(32)
    app.logger.warning("SECRET_KEY not set; using a random key for this process.")

app.config.update(
    SECRET_KEY=secret_key,
    MAX_CONTENT_LENGTH=16 * 1024,  # Comfortably above the field limits.
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
)

db.init_db()


# --- CSRF protection --------------------------------------------------------

def get_csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


app.jinja_env.globals["csrf_token"] = get_csrf_token


@app.before_request
def verify_csrf_token():
    if request.method != "POST":
        return
    expected = session.get("csrf_token", "")
    submitted = request.form.get("csrf_token", "")
    # Compare as bytes: compare_digest raises TypeError on non-ASCII str input.
    if not expected or not hmac.compare_digest(expected.encode(), submitted.encode()):
        abort(400, description="Your session expired or the form was invalid. Reload the page and try again.")


@app.after_request
def set_security_headers(response):
    response.headers.setdefault(
        "Content-Security-Policy",
        "default-src 'self'; script-src 'self'; style-src 'self'; object-src 'none'; "
        "base-uri 'none'; form-action 'self'; frame-ancestors 'none'",
    )
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Referrer-Policy", "same-origin")
    return response


# --- Comment handling -------------------------------------------------------

def validate_comment(name, message):
    errors = []
    if not name:
        errors.append("Name is required.")
    elif len(name) > MAX_NAME_LENGTH:
        errors.append(f"Name must be at most {MAX_NAME_LENGTH} characters.")
    elif _NAME_FORBIDDEN.search(name):
        errors.append("Name contains invalid characters.")

    if not message:
        errors.append("Message is required.")
    elif len(message) > MAX_MESSAGE_LENGTH:
        errors.append(f"Message must be at most {MAX_MESSAGE_LENGTH} characters.")
    elif _MESSAGE_FORBIDDEN.search(message):
        errors.append("Message contains invalid characters.")
    return errors


@app.route("/")
def index():
    return render_template(
        "index.html",
        errors=[],
        name="",
        message="",
        max_name=MAX_NAME_LENGTH,
        max_message=MAX_MESSAGE_LENGTH,
    )


@app.route("/post_comment", methods=["POST"])
def post_comment():
    name = request.form.get("name", "").strip()
    # Browsers submit textarea line breaks as CRLF; normalise so length checks are fair.
    message = request.form.get("message", "").replace("\r\n", "\n").strip()

    errors = validate_comment(name, message)
    if errors:
        return render_template(
            "index.html",
            errors=errors,
            name=name,
            message=message,
            max_name=MAX_NAME_LENGTH,
            max_message=MAX_MESSAGE_LENGTH,
        ), 400

    db.add_comment(name, message)
    # 303 See Other: refreshing the board page will not resubmit the form.
    return redirect(url_for("board"), code=303)


@app.route("/api/comments", methods=["GET"])
def api_comments():
    rows = db.get_comments(MAX_COMMENTS_SHOWN)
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
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")
