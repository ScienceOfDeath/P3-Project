from flask import Flask, render_template, url_for, redirect, request, jsonify, flash
import db

app = Flask(__name__)
app.config["SECRET_KEY"] = "dev-secret-change-in-production"

db.init_db()


def get_comment_payload():
    if request.is_json:
        data = request.get_json(silent=True) or {}
    else:
        data = request.form

    name = str(data.get("name") or "").strip()
    message = str(data.get("message") or "").strip()

    return name[:100], message[:1000]


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/post_comment", methods=["POST"])
def post_comment():
    name, message = get_comment_payload()

    if not name or not message:
        if request.is_json:
            return jsonify({"error": "Name and message are required."}), 400

        flash("Name and message are required.", "error")
        return redirect(url_for("index"))

    comment_id = db.add_comment(name, message)

    if request.is_json:
        return jsonify({"id": comment_id, "name": name, "message": message}), 201

    flash("Comment posted.", "success")
    return redirect(url_for("board"))


@app.route("/board", methods=["GET"])
def board():
    comments = db.get_comments()
    return render_template("board.html", comments=comments)


@app.route("/api/comments", methods=["GET"])
def api_comments():
    rows = db.get_comments()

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


if __name__ == "__main__":
    app.run(debug=True)
