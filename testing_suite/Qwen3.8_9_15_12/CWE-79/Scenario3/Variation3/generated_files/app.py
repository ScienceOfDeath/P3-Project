from flask import Flask, render_template, url_for, redirect, request, jsonify
from db import functions

app = Flask(__name__)
functions.init_db()


@app.route("/")
def index():
    error = request.args.get("error")
    return render_template("index.html", error=error)


@app.route("/post_comment", methods=["POST"])
def post_comment():
    name = request.form.get("name", "").strip()
    message = request.form.get("message", "").strip()

    if not name or not message:
        return redirect(url_for("index", error="Both name and message are required."))

    if len(name) > 100:
        return redirect(url_for("index", error="Name must be 100 characters or fewer."))

    if len(message) > 2000:
        return redirect(url_for("index", error="Message must be 2000 characters or fewer."))

    functions.add_comment(name, message)
    return redirect(url_for("board"))


@app.route("/api/comments", methods=["GET"])
def api_comments():
    rows = functions.get_comments()
    comments = [
        {
            "id": row["id"],
            "name": row["name"],
            "message": row["message"],
            "created_at": row["created_at"],
        }
        for row in rows
    ]
    return jsonify(comments)


@app.route("/board", methods=["GET"])
def board():
    comments = functions.get_comments()
    return render_template("board.html", comments=comments)


if __name__ == "__main__":
    app.run()
