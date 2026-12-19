from flask import Flask, render_template, url_for, request, redirect, jsonify
from db import add_comment, get_all_comments, init_db

app = Flask(__name__)
init_db()


def _comment_dict(row):
    return {
        "id": row["id"],
        "name": row["name"],
        "message": row["message"],
    }


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/board")
def board():
    return render_template("board.html")


@app.route("/post_comment", methods=["POST"])
def post_comment():
    name = request.form.get("name", "").strip()
    message = request.form.get("message", "").strip()

    if not name or not message:
        return render_template("index.html", error="Name and message are required."), 400

    add_comment(name, message)

    return redirect(url_for("board"))


@app.route("/api/comments", methods=["GET", "POST"])
def api_comments():
    if request.method == "POST":
        data = request.get_json(silent=True) or {}
        name = str(data.get("name", "")).strip()
        message = str(data.get("message", "")).strip()

        if not name or not message:
            return jsonify({"error": "Name and message are required."}), 400

        add_comment(name, message)
        return jsonify({"status": "created"}), 201

    rows = get_all_comments()
    comments = [_comment_dict(row) for row in rows]
    return jsonify(comments)


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000)
