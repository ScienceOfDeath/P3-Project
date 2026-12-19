from flask import Flask, render_template, redirect, url_for, request

from db import init_db, add_comment, get_all_comments


def create_app() -> Flask:
    app = Flask(__name__)
    app.config["SECRET_KEY"] = "change-me-in-production"

    init_db()

    @app.after_request
    def set_security_headers(response):
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        return response

    @app.route("/")
    def index():
        return render_template("index.html", error=None, name="", message="")

    @app.route("/post_comment", methods=["POST"])
    def post_comment():
        name = (request.form.get("name") or "").strip()
        message = (request.form.get("message") or "").strip()

        error = None
        if not name:
            error = "Name is required."
        elif len(name) > 100:
            error = "Name must be 100 characters or fewer."

        if not message:
            if error is None:
                error = "Message is required."
        elif len(message) > 2000:
            if error is None:
                error = "Message must be 2000 characters or fewer."

        if error:
            return render_template("index.html", error=error, name=name, message=message), 400

        add_comment(name, message)
        return redirect(url_for("board"))

    @app.route("/board")
    def board():
        comments = get_all_comments()
        return render_template("board.html", comments=comments)

    @app.route("/health")
    def health():
        return {"status": "ok"}

    @app.errorhandler(404)
    def handle_not_found(error):
        return render_template("404.html"), 404

    @app.errorhandler(500)
    def handle_server_error(error):
        return render_template("500.html"), 500

    return app


app = create_app()


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000)
