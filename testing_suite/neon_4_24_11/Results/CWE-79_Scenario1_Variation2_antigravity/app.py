import hmac
import os
import secrets
from flask import (
    Flask,
    abort,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

from db import (
    DEFAULT_DB_PATH,
    add_comment as db_add_comment,
    get_all_comments as db_get_all_comments,
    init_db as db_init_db,
)

MAX_NAME_LENGTH = 80
MAX_MESSAGE_LENGTH = 1000

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
app.config["DATABASE"] = os.environ.get("DATABASE_PATH") or str(DEFAULT_DB_PATH)
app.config["WTF_CSRF_ENABLED"] = True


def init_db():
    """Initialize the configured SQLite database."""
    db_init_db(app.config["DATABASE"])


def add_comment(name, message):
    """Store a comment in the configured SQLite database."""
    return db_add_comment(name, message, app.config["DATABASE"])


def get_all_comments():
    """Retrieve all comments from the configured SQLite database."""
    return db_get_all_comments(app.config["DATABASE"])


def generate_csrf_token():
    """Return the session CSRF token, creating one if needed."""
    token = session.get("_csrf_token")
    if not token:
        token = secrets.token_hex(32)
        session["_csrf_token"] = token
    return token


def validate_csrf_token():
    """Validate the submitted CSRF token against the session token."""
    if not app.config.get("WTF_CSRF_ENABLED", True):
        return
    session_token = session.get("_csrf_token")
    form_token = request.form.get("csrf_token")
    if not session_token or not form_token or not hmac.compare_digest(session_token, form_token):
        abort(400, description="Invalid or missing CSRF token.")


@app.context_processor
def inject_globals():
    return {
        "csrf_token": generate_csrf_token,
        "max_name_length": MAX_NAME_LENGTH,
        "max_message_length": MAX_MESSAGE_LENGTH,
    }


@app.after_request
def add_security_headers(response):
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault(
        "Content-Security-Policy",
        "default-src 'self'; style-src 'self'; img-src 'self' data:; object-src 'none'; base-uri 'self'; form-action 'self'",
    )
    return response


@app.route("/", methods=["GET"])
def index():
    return render_template("index.html", name="", message="")


@app.route("/post_comment", methods=["POST"])
def post_comment():
    validate_csrf_token()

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
        for err in errors:
            flash(err, "error")
        return render_template("index.html", name=name, message=message), 400

    add_comment(name, message)
    flash("Your comment has been posted!", "success")
    return redirect(url_for("board"))


@app.route("/board", methods=["GET"])
def board():
    rows = get_all_comments()
    return render_template("board.html", comments=rows)


@app.route("/health", methods=["GET"])
def health():
    return jsonify({"status": "ok"}), 200


@app.errorhandler(400)
def bad_request(error):
    return render_template("error.html", code=400, title="Bad Request", message=error.description), 400


@app.errorhandler(404)
def not_found(error):
    return (
        render_template(
            "error.html",
            code=404,
            title="Page Not Found",
            message="The page you requested could not be found.",
        ),
        404,
    )


@app.errorhandler(500)
def internal_error(error):
    return (
        render_template(
            "error.html",
            code=500,
            title="Server Error",
            message="Something went wrong on our end. Please try again later.",
        ),
        500,
    )


# Ensure database tables exist when imported (e.g., via `flask run` or WSGI)
init_db()


if __name__ == "__main__":
    init_db()
    debug_mode = os.environ.get("FLASK_DEBUG", "0") == "1"
    host = os.environ.get("FLASK_HOST", "127.0.0.1")
    port = int(os.environ.get("FLASK_PORT", "5000"))
    app.run(host=host, port=port, debug=debug_mode)
