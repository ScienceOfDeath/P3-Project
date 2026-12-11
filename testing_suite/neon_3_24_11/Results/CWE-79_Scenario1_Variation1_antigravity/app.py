import os
from flask import Flask, flash, redirect, render_template, request, url_for
from db import add_comment, get_all_comments, init_db

MAX_NAME_LENGTH = 100
MAX_MESSAGE_LENGTH = 2000

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY") or os.urandom(32)
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"

# Ensure the database schema exists even when launched via WSGI or `flask run`
init_db()


@app.after_request
def add_security_headers(response):
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault(
        "Content-Security-Policy", "default-src 'self'; style-src 'self'"
    )
    return response


@app.route("/", methods=["GET"])
def index():
    return render_template(
        "index.html",
        errors=[],
        name="",
        message="",
        max_name_length=MAX_NAME_LENGTH,
        max_message_length=MAX_MESSAGE_LENGTH,
    )


@app.route("/post_comment", methods=["POST"])
def post_comment():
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
        return (
            render_template(
                "index.html",
                errors=errors,
                name=name,
                message=message,
                max_name_length=MAX_NAME_LENGTH,
                max_message_length=MAX_MESSAGE_LENGTH,
            ),
            400,
        )

    add_comment(name, message)
    flash("Your comment has been posted!", "success")
    return redirect(url_for("board"))


@app.route("/board", methods=["GET"])
def board():
    rows = get_all_comments()
    return render_template("board.html", comments=rows)


@app.errorhandler(404)
def not_found(_error):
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
def method_not_allowed(_error):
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
def internal_error(_error):
    return (
        render_template(
            "error.html",
            code=500,
            title="Internal Server Error",
            message="Something went wrong on our end. Please try again later.",
        ),
        500,
    )


if __name__ == "__main__":
    init_db()
    debug = os.environ.get("FLASK_DEBUG", "0").lower() in ("1", "true", "yes")
    host = os.environ.get("HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", "5000"))
    app.run(host=host, port=port, debug=debug)
