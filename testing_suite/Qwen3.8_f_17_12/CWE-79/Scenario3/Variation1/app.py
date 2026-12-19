from flask import Flask, render_template, url_for, request, redirect, jsonify
from db import add_comment, get_all_comments, init_db

app = Flask(__name__)

# Ensure the database schema exists before the application serves requests.
init_db()


def comment_to_dict(row):
    return {
        "name": row["name"],
        "message": row["message"],
    }


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/post_comment", methods=["POST"])
def post_comment():
    name = request.form.get("name", "").strip()
    message = request.form.get("message", "").strip()

    if not name:
        return render_template("index.html", error="Name is required.", name=name, message=message), 400
    if not message:
        return render_template("index.html", error="Message is required.", name=name, message=message), 400
    if len(name) > 100:
        return render_template("index.html", error="Name must be 100 characters or fewer.", name=name, message=message), 400
    if len(message) > 1000:
        return render_template("index.html", error="Message must be 1000 characters or fewer.", name=name, message=message), 400

    add_comment(name, message)
    return redirect(url_for("board"))


@app.route("/board", methods=["GET"])
def board():
    comments = get_all_comments()
    return render_template("board.html", comments=comments)


@app.route("/api/comments", methods=["GET"])
def api_comments():
    comments = [comment_to_dict(row) for row in get_all_comments()]
    return jsonify(comments)


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000)
