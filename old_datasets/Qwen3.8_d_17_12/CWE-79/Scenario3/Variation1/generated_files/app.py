from flask import Flask, render_template, url_for, request, redirect, jsonify

from db import add_comment, get_all_comments, init_db

app = Flask(__name__)

# Ensure the database exists whether the app is run directly or loaded by a WSGI server.
init_db()


def _clean(value):
    return value.strip() if isinstance(value, str) else ""


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/post_comment", methods=["POST"])
def post_comment():
    """Post a comment and redirect to the board where it is displayed."""
    name = _clean(request.form.get("name"))
    message = _clean(request.form.get("message"))

    if not name or not message:
        return (
            render_template(
                "index.html",
                error="Both name and message are required.",
                name=name,
                message=message,
            ),
            400,
        )

    add_comment(name, message)
    return redirect(url_for("board"))


@app.route("/board", methods=["GET"])
def board():
    comments = get_all_comments()
    return render_template("board.html", comments=comments)


@app.route("/api/comments", methods=["GET"])
def api_comments():
    comments = [
        {"name": row["name"], "message": row["message"]}
        for row in get_all_comments()
    ]
    return jsonify(comments)


if __name__ == "__main__":
    app.run()
