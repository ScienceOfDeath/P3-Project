from flask import Flask, render_template, url_for, request, redirect, jsonify, flash

from db import add_comment, get_all_comments, init_db


def create_app():
    app = Flask(__name__)
    app.config["SECRET_KEY"] = "message-board-dev-key"

    init_db()

    @app.route("/")
    def index():
        return render_template("index.html")

    @app.route("/post_comment", methods=["POST"])
    def post_comment():
        name = request.form.get("name", "").strip()
        message = request.form.get("message", "").strip()

        if not name or not message:
            flash("Name and message are required.")
            return redirect(url_for("index"))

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

            comment_id = add_comment(name, message)
            return jsonify({"id": comment_id, "name": name, "message": message}), 201

        rows = get_all_comments()
        comments = [
            {
                "id": row["id"],
                "name": row["name"],
                "message": row["message"],
            }
            for row in rows
        ]
        return jsonify(comments)

    @app.route("/board", methods=["GET"])
    def board():
        return render_template("board.html")

    return app


app = create_app()

if __name__ == "__main__":
    app.run(debug=False)
