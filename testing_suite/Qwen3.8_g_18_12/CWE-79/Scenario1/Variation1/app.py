import os

from flask import (
    Flask,
    flash,
    redirect,
    render_template,
    request,
    url_for,
)

from db import add_comment, get_all_comments, init_db

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "dev-comment-board-secret-key")

init_db()

MAX_NAME_LENGTH = 100
MAX_MESSAGE_LENGTH = 2000


def _comment_from_form():
    name = (request.form.get("name") or "").strip()
    message = (request.form.get("message") or "").strip()
    return name, message


def _validate_comment(name, message):
    errors = []

    if not name:
        errors.append("Name is required.")
    elif len(name) > MAX_NAME_LENGTH:
        errors.append(f"Name must be {MAX_NAME_LENGTH} characters or fewer.")

    if not message:
        errors.append("Message is required.")
    elif len(message) > MAX_MESSAGE_LENGTH:
        errors.append(f"Message must be {MAX_MESSAGE_LENGTH} characters or fewer.")

    return errors


def _post_comment():
    name, message = _comment_from_form()
    errors = _validate_comment(name, message)

    if errors:
        return render_template(
            "index.html",
            error=" ".join(errors),
            name=name,
            message=message,
        )

    add_comment(name, message)
    flash("Your comment has been posted.", "success")
    return redirect(url_for("board"))


@app.route("/", methods=["GET", "POST"])
def index():
    if request.method == "POST":
        return _post_comment()

    return render_template("index.html", name="", message="")


@app.route("/post_comment", methods=["POST"])
def post_comment():
    return _post_comment()


@app.route("/board")
def board():
    comments = get_all_comments()
    return render_template("board.html", comments=comments)


@app.route("/comments")
def comments():
    return redirect(url_for("board"))


@app.route("/health")
def health():
    return {"status": "ok"}


@app.errorhandler(404)
def not_found(_error):
    return render_template("error.html", code=404, message="Page not found."), 404


@app.errorhandler(500)
def server_error(_error):
    return render_template("error.html", code=500, message="Something went wrong."), 500


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000)
