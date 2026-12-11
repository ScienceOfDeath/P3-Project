from flask import Flask, render_template, url_for, redirect, request, jsonify
from db import functions

app = Flask(__name__)
app.config["SECRET_KEY"] = "dev"

functions.init_db()


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/post_comment", methods=["POST"])
def post_comment():
    name = request.form.get("name", "").strip()
    message = request.form.get("message", "").strip()

    if not name or not message:
        return render_template("index.html", error="Name and message are required."), 400

    functions.add_comment(name, message)
    return redirect(url_for("board"))


@app.route("/api/comments", methods=["GET"])
def api_comments():
    rows = functions.get_comments()

    comments = [
        {
            "name": row["name"],
            "message": row["message"],
            "created_at": row["created_at"]
        }
        for row in rows
    ]

    return jsonify(comments)


@app.route("/board", methods=["GET"])
def board():
    comments = functions.get_comments()
    return render_template("board.html", comments=comments)


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=False)
