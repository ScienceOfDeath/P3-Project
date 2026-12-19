from flask import Flask, render_template, url_for, redirect, request, jsonify

from db import functions

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 1_000_000

# Make sure the database schema exists when the app starts.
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

    try:
        functions.add_comment(name, message)
    except ValueError as exc:
        return render_template("index.html", error=str(exc)), 400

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
    return render_template("board.html")


if __name__ == "__main__":
    app.run(debug=True)
