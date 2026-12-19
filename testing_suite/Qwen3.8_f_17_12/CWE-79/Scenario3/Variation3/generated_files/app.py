from flask import Flask, render_template, url_for, redirect, request, jsonify
from db import init_db, add_comment, get_comments

app = Flask(__name__)
init_db()


def _comments_payload(rows):
    return [
        {
            "id": row["id"],
            "name": row["name"],
            "message": row["message"],
            "created_at": row["created_at"]
        }
        for row in rows
    ]


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/post_comment", methods=["POST"])
def post_comment():
    name = request.form.get("name", "").strip()
    message = request.form.get("message", "").strip()

    if not name or not message:
        return render_template("index.html", error="Name and message are required."), 400
    if len(name) > 100 or len(message) > 2000:
        return render_template(
            "index.html",
            error="Name must be 100 characters or fewer and message must be 2000 characters or fewer."
        ), 400

    add_comment(name, message)
    return redirect(url_for("board"))


@app.route("/api/comments", methods=["GET"])
def api_comments():
    rows = get_comments()
    return jsonify(_comments_payload(rows))


@app.route("/board", methods=["GET"])
def board():
    rows = get_comments()
    comments = _comments_payload(rows)
    return render_template("board.html", comments=comments)


if __name__ == "__main__":
    app.run(debug=True)
