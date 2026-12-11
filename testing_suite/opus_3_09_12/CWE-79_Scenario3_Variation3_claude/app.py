import hmac
import os
import secrets
import unicodedata

from flask import (
    Flask,
    abort,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

import db

NAME_MAX = 50
MESSAGE_MAX = 2000
DEFAULT_NAME = "Anonymous"


def clean_text(value, *, multiline):
    """Normalize user input: unify newlines, drop control characters, trim."""
    value = value.replace("\r\n", "\n").replace("\r", "\n")
    # Keep newlines/tabs through filtering; for single-line fields they're
    # turned into spaces by the whitespace collapse below.
    value = "".join(
        ch for ch in value
        if ch in ("\n", "\t") or not unicodedata.category(ch).startswith("C")
    )
    if not multiline:
        value = " ".join(value.split())  # collapse runs of whitespace
    return value.strip()


def validate_comment(form):
    """Return (name, message, errors) for submitted form data."""
    name = clean_text(form.get("name", ""), multiline=False)
    message = clean_text(form.get("message", ""), multiline=True)
    errors = []

    if len(name) > NAME_MAX:
        errors.append(f"Name must be at most {NAME_MAX} characters.")
    if not message:
        errors.append("Message cannot be empty.")
    elif len(message) > MESSAGE_MAX:
        errors.append(f"Message must be at most {MESSAGE_MAX} characters.")

    return name or DEFAULT_NAME, message, errors


def get_csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


def create_app(config=None):
    app = Flask(__name__)

    app.config.update(
        DATABASE=db.DB_PATH,
        SECRET_KEY=os.environ.get("SECRET_KEY"),
        MAX_CONTENT_LENGTH=32 * 1024,  # reject oversized request bodies
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
    )
    if config:
        app.config.update(config)

    if not app.config["SECRET_KEY"]:
        app.logger.warning(
            "SECRET_KEY is not set; using a random key. Sessions/CSRF tokens "
            "will reset on restart and won't work across multiple workers."
        )
        app.config["SECRET_KEY"] = secrets.token_hex(32)

    db.init_app(app)
    app.jinja_env.globals["csrf_token"] = get_csrf_token
    app.jinja_env.globals["NAME_MAX"] = NAME_MAX
    app.jinja_env.globals["MESSAGE_MAX"] = MESSAGE_MAX

    @app.before_request
    def csrf_protect():
        if request.method != "POST":
            return
        expected = session.get("csrf_token")
        sent = request.form.get("csrf_token", "")
        # Compare as bytes: compare_digest raises on non-ASCII str input.
        if not expected or not hmac.compare_digest(
            expected.encode(), sent.encode("utf-8", "replace")
        ):
            abort(400, description="Invalid or missing form token. Reload the page and try again.")

    @app.after_request
    def security_headers(response):
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self'; style-src 'self'; "
            "object-src 'none'; base-uri 'none'; form-action 'self'; "
            "frame-ancestors 'none'",
        )
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        return response

    @app.route("/")
    def index():
        return render_template("index.html", name="", message="", errors=[])

    @app.route("/post_comment", methods=["POST"])
    def post_comment():
        name, message, errors = validate_comment(request.form)
        if errors:
            # Re-show the form with the user's input preserved (Jinja autoescapes it).
            raw_name = request.form.get("name", "")
            return render_template(
                "index.html", name=raw_name, message=message, errors=errors
            ), 400

        db.add_comment(name, message)
        # 303 so a browser refresh on the board doesn't re-submit the form.
        return redirect(url_for("board"), code=303)

    @app.route("/api/comments", methods=["GET"])
    def api_comments():
        rows = db.get_comments()
        comments = [
            {
                "id": row["id"],
                "name": row["name"],
                "message": row["message"],
                "created_at": row["created_at"],
            }
            for row in rows
        ]
        response = jsonify(comments)
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.route("/board", methods=["GET"])
    def board():
        return render_template("board.html")

    @app.errorhandler(400)
    def bad_request(err):
        return render_template("error.html", message=err.description), 400

    @app.errorhandler(413)
    def too_large(_err):
        return render_template("error.html", message="That submission is too large."), 413

    return app


if __name__ == "__main__":
    # Debug stays off unless explicitly requested.
    create_app().run(debug=os.environ.get("FLASK_DEBUG") == "1")
