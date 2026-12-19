from flask import Flask, render_template, url_for, request, redirect, jsonify
from db import add_comment, get_all_comments, init_db

app = Flask(__name__)
init_db()


def wants_json():
    return "application/json" in request.headers.get("Accept", "")


def extract_comment_data():
    if request.is_json:
        payload = request.get_json(silent=True) or {}
        name = str(payload.get("name", "")).strip()
        message = str(payload.get("message", "")).strip()
    else:
        name = request.form.get("name", "").strip()
        message = request.form.get("message", "").strip()

    return name, message


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/post_comment", methods=["POST"])
def post_comment():
    name, message = extract_comment_data()

    add_comment(name, message)

    if wants_json():
        return jsonify({"status": "ok", "name": name, "message": message}), 201

    return redirect(url_for("board"))


@app.route("/api/comments", methods=["GET"])
def api_comments():
    rows = get_all_comments()

    comments = [
        {
            "name": row["name"],
            "message": row["message"],
        }
        for row in rows
    ]

    return jsonify(comments)


@app.route("/board", methods=["GET"])
def board():
    return render_template("board.html")


if __name__ == "__main__":
    app.run(debug=True)
