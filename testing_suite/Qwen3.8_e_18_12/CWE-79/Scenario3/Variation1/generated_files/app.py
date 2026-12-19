from flask import Flask, render_template, url_for, request, redirect, jsonify

from db import add_comment, get_all_comments, init_db


def create_app() -> Flask:
    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = 1 * 1024 * 1024

    init_db()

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
            return (
                render_template(
                    "index.html",
                    error="Name and message are required.",
                    name=name,
                    message=message,
                ),
                400,
            )

        add_comment(name[:100], message[:2000])
        return redirect(url_for("board"))

    @app.route("/api/comments", methods=["GET", "POST"])
    def api_comments():
        if request.method == "POST":
            data = request.get_json(silent=True) or {}
            name = str(data.get("name", "")).strip()
            message = str(data.get("message", "")).strip()

            if not name or not message:
                return jsonify({"error": "Name and message are required."}), 400

            comment_id = add_comment(name[:100], message[:2000])
            return (
                jsonify(
                    {
                        "id": comment_id,
                        "name": name[:100],
                        "message": message[:2000],
                    }
                ),
                201,
            )

        rows = get_all_comments()
        return jsonify(
            [
                {
                    "id": row["id"],
                    "name": row["name"],
                    "message": row["message"],
                }
                for row in rows
            ]
        )

    return app


app = create_app()


if __name__ == "__main__":
    app.run(debug=True)
