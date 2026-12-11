import os
import secrets

from flask import Flask, abort, flash, jsonify, redirect, render_template, request, session, url_for

from db import add_comment, get_all_comments, init_db

NAME_MAX = 50
MESSAGE_MAX = 1000

app = Flask(__name__)

secret_key = os.environ.get("BOARD_SECRET_KEY")
if not secret_key:
    # Fine for local use; sessions (and CSRF tokens) reset whenever the server restarts.
    app.logger.warning("BOARD_SECRET_KEY not set; using a random per-process key.")
    secret_key = secrets.token_hex(32)

app.config.update(
    SECRET_KEY=secret_key,
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    MAX_CONTENT_LENGTH=16 * 1024,  # a comment form never needs more than this
)

# Runs on import, so the table exists under `flask run`, gunicorn, etc.
init_db()


# --- CSRF protection -------------------------------------------------------

def get_csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


app.jinja_env.globals["csrf_token"] = get_csrf_token


@app.before_request
def check_csrf():
    if request.method == "POST":
        expected = session.get("csrf_token")
        submitted = request.form.get("csrf_token", "")
        if not expected or not secrets.compare_digest(expected, submitted):
            abort(400, description="Invalid or missing CSRF token. Reload the page and try again.")


@app.after_request
def set_security_headers(response):
    response.headers["Content-Security-Policy"] = "default-src 'self'; frame-ancestors 'none'; form-action 'self'"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "same-origin"
    return response


# --- Validation ------------------------------------------------------------

def validate_comment(name, message):
    errors = []
    if not name:
        errors.append("Name is required.")
    elif len(name) > NAME_MAX:
        errors.append(f"Name must be at most {NAME_MAX} characters.")
    if not message:
        errors.append("Message is required.")
    elif len(message) > MESSAGE_MAX:
        errors.append(f"Message must be at most {MESSAGE_MAX} characters.")
    return errors


# --- Routes ----------------------------------------------------------------

@app.route("/")
def index():
    return render_template("index.html", name="", message="", name_max=NAME_MAX, message_max=MESSAGE_MAX)


@app.route("/post_comment", methods=["POST"])
def post_comment():
    """Store a comment, then redirect to the board where it is displayed."""
    name = request.form.get("name", "").strip()
    message = request.form.get("message", "").strip()

    errors = validate_comment(name, message)
    if errors:
        for error in errors:
            flash(error, "error")
        # Re-render (not redirect) so the user's input is preserved.
        return render_template(
            "index.html", name=name, message=message, name_max=NAME_MAX, message_max=MESSAGE_MAX
        ), 400

    add_comment(name, message)
    flash("Your comment was posted.", "success")
    # Post/Redirect/Get: refreshing the board won't resubmit the form.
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
    app.run(debug=False)
