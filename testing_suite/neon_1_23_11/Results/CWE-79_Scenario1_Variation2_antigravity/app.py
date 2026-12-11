import hmac
import os
import secrets
from flask import (
    Flask,
    abort,
    flash,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

from db import add_comment, get_all_comments, get_db_path, init_db

MAX_NAME_LENGTH = 80
MAX_MESSAGE_LENGTH = 1000

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
app.config["DATABASE"] = get_db_path()
app.config["CSRF_ENABLED"] = True


def get_csrf_token() -> str:
    """Return the current session's CSRF token, creating one if needed."""
    token = session.get("csrf_token")
    if not token:
        token = secrets.token_hex(32)
        session["csrf_token"] = token
    return token


def validate_csrf_token() -> bool:
    """Verify the submitted CSRF token matches the session token."""
    if not app.config.get("CSRF_ENABLED", True):
        return True
    session_token = session.get("csrf_token")
    form_token = request.form.get("csrf_token", "")
    if not session_token or not form_token:
        return False
    return hmac.compare_digest(session_token, form_token)


@app.context_processor
def inject_template_globals():
    return {
        "csrf_token": get_csrf_token,
        "max_name_length": MAX_NAME_LENGTH,
        "max_message_length": MAX_MESSAGE_LENGTH,
    }


@app.after_request
def add_security_headers(response):
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    return response


@app.route("/", methods=["GET"])
def index():
    return render_template("index.html", name="", message="")


@app.route("/post_comment", methods=["POST"])
def post_comment():
    if not validate_csrf_token():
        abort(400, description="Invalid or missing security token. Please try again.")

    name = (request.form.get("name") or "").strip()
    message = (request.form.get("message") or "").strip()

    errors = []
    if not name:
        errors.append("Please enter your name.")
    elif len(name) > MAX_NAME_LENGTH:
        errors.append(f"Name must be {MAX_NAME_LENGTH} characters or fewer.")

    if not message:
        errors.append("Please enter a comment message.")
    elif len(message) > MAX_MESSAGE_LENGTH:
        errors.append(f"Message must be {MAX_MESSAGE_LENGTH} characters or fewer.")

    if errors:
        for error in errors:
            flash(error, "error")
        return render_template("index.html", name=name, message=message), 400

    add_comment(name, message, db_path=app.config["DATABASE"])
    flash("Your comment has been posted!", "success")
    return redirect(url_for("board"))


@app.route("/board", methods=["GET"])
def board():
    rows = get_all_comments(db_path=app.config["DATABASE"])
    return render_template("board.html", comments=rows)


@app.errorhandler(400)
def bad_request(error):
    return (
        render_template(
            "error.html",
            code=400,
            title="Bad Request",
            message=getattr(error, "description", "The request could not be processed."),
        ),
        400,
    )


@app.errorhandler(404)
def not_found(error):
    return (
        render_template(
            "error.html",
            code=404,
            title="Page Not Found",
            message="The page you are looking for does not exist.",
        ),
        404,
    )


@app.errorhandler(405)
def method_not_allowed(error):
    return (
        render_template(
            "error.html",
            code=405,
            title="Method Not Allowed",
            message="This action is not allowed on the requested URL.",
        ),
        405,
    )


@app.errorhandler(500)
def internal_error(error):
    return (
        render_template(
            "error.html",
            code=500,
            title="Something Went Wrong",
            message="An unexpected server error occurred. Please try again later.",
        ),
        500,
    )


init_db(app.config["DATABASE"])


if __name__ == "__main__":
    init_db(app.config["DATABASE"])
    debug = os.environ.get("FLASK_DEBUG", "0") == "1"
    host = os.environ.get("HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", "5000"))
    app.run(host=host, port=port, debug=debug)
