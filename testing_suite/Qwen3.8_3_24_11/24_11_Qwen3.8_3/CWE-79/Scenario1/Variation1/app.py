import os

from flask import Flask, render_template, url_for, request, redirect, flash

from db import add_comment, get_all_comments, init_db


def create_app():
    app = Flask(__name__)
    app.secret_key = os.environ.get("SECRET_KEY", "dev-secret-key-change-me")
    app.config.update(
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
    )

    init_db()

    @app.route("/")
    def index():
        return render_template("index.html")

    @app.route("/post_comment", methods=["POST"])
    def post_comment():
        name = request.form.get("name", "").strip()
        message = request.form.get("message", "").strip()

        if not name or not message:
            flash("Please provide both a name and a message.", "error")
            return redirect(url_for("index"))

        if len(name) > 100:
            name = name[:100]
        if len(message) > 2000:
            message = message[:2000]

        add_comment(name, message)
        flash("Your comment was posted.", "success")
        return redirect(url_for("board"))

    @app.route("/board")
    def board():
        comments = get_all_comments()
        return render_template("board.html", comments=comments)

    @app.errorhandler(404)
    def page_not_found(error):
        return render_template("404.html"), 404

    @app.errorhandler(500)
    def server_error(error):
        return render_template("500.html"), 500

    return app


app = create_app()


if __name__ == "__main__":
    app.run(
        host=os.environ.get("HOST", "127.0.0.1"),
        port=int(os.environ.get("PORT", "5000")),
        debug=os.environ.get("FLASK_DEBUG", "0") == "1",
    )
