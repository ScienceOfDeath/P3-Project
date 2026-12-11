import os
import secrets

from flask import (
    Flask, abort, flash, jsonify, redirect, render_template, request, session, url_for,
)

import db

MAX_NAME_LEN = 50
MAX_MESSAGE_LEN = 1000

app = Flask(__name__)
# Set SECRET_KEY in the environment for production; the random fallback means
# sessions (and CSRF tokens) are invalidated whenever the server restarts.
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["MAX_CONTENT_LENGTH"] = 16 * 1024  # reject oversized request bodies

db.init_db()


# --- CSRF protection --------------------------------------------------------

def get_csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


app.jinja_env.globals["csrf_token"] = get_csrf_token


@app.before_request
def check_csrf():
    if request.method == "POST":
        sent = request.form.get("csrf_token", "")
        expected = session.get("csrf_token", "")
        if not expected or not secrets.compare_digest(sent, expected):
            abort(400, description="Invalid or missing CSRF token. Reload the page and try again.")


# --- Routes -----------------------------------------------------------------

@app.route("/")
def index():
    return render_template(
        "index.html", max_name_len=MAX_NAME_LEN, max_message_len=MAX_MESSAGE_LEN
    )


@app.route("/post_comment", methods=["POST"])
def post_comment():
    name = request.form.get("name", "").strip()
    message = request.form.get("message", "").strip()

    errors = []
    if not name:
        errors.append("Name is required.")
    elif len(name) > MAX_NAME_LEN:
        errors.append(f"Name must be at most {MAX_NAME_LEN} characters.")
    if not message:
        errors.append("Message is required.")
    elif len(message) > MAX_MESSAGE_LEN:
        errors.append(f"Message must be at most {MAX_MESSAGE_LEN} characters.")

    if errors:
        for error in errors:
            flash(error)
        return redirect(url_for("index"))

    db.add_comment(name, message)
    # Post/Redirect/Get: refreshing the board page won't resubmit the form.
    return redirect(url_for("board"))


@app.route("/api/comments", methods=["GET"])
def api_comments():
    rows = db.get_comments()
    comments = [
        {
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
    app.run()
