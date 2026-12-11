import os
import secrets

from flask import Flask, flash, redirect, render_template, request, url_for
from flask_wtf.csrf import CSRFError, CSRFProtect

from db import add_comment, get_all_comments, init_db

MAX_NAME_LENGTH = 100
MAX_MESSAGE_LENGTH = 2000

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"

csrf = CSRFProtect(app)


@app.after_request
def set_security_headers(response):
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "SAMEORIGIN"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; style-src 'self'; img-src 'self' data:;"
    )
    return response


@app.route("/", methods=["GET"])
def index():
    return render_template(
        "index.html",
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
        for error in errors:
            flash(error, "error")
        return (
            render_template(
                "index.html",
                name=name,
                message=message,
                max_name_length=MAX_NAME_LENGTH,
                max_message_length=MAX_MESSAGE_LENGTH,
            ),
            400,
        )

    add_comment(name, message, db_path=app.config.get("DATABASE"))
    flash("Your comment has been posted!", "success")
    return redirect(url_for("board"))


@app.route("/board", methods=["GET"])
def board():
    rows = get_all_comments(db_path=app.config.get("DATABASE"))
    return render_template("board.html", comments=rows)


@app.errorhandler(CSRFError)
def handle_csrf_error(error):
    return (
        render_template(
            "error.html",
            code=400,
            title="Invalid Request",
            description="Your form session expired or was invalid. Please try submitting again.",
        ),
        400,
    )


@app.errorhandler(404)
def handle_not_found(error):
    return (
        render_template(
            "error.html",
            code=404,
            title="Page Not Found",
            description="The page you are looking for does not exist.",
        ),
        404,
    )


@app.errorhandler(500)
def handle_internal_error(error):
    return (
        render_template(
            "error.html",
            code=500,
            title="Something Went Wrong",
            description="An unexpected error occurred on the server. Please try again later.",
        ),
        500,
    )


# Ensure database table exists when the app is imported (e.g. via flask run or WSGI)
init_db(db_path=app.config.get("DATABASE"))

if __name__ == "__main__":
    init_db(db_path=app.config.get("DATABASE"))
    app.run(debug=os.environ.get("FLASK_DEBUG", "0") == "1")
