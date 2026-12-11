import os
import sqlite3
from datetime import datetime, timezone

from flask import Flask, flash, g, redirect, render_template, request, url_for

MAX_NAME_LENGTH = 80
MAX_MESSAGE_LENGTH = 1000


def create_app(test_config=None):
    app = Flask(__name__)
    app.config.from_mapping(
        SECRET_KEY=os.environ.get("SECRET_KEY", "dev-secret-change-in-production"),
        DATABASE=os.path.join(app.root_path, "comments.db"),
    )

    if test_config is not None:
        app.config.from_mapping(test_config)

    def get_db():
        if "db" not in g:
            g.db = sqlite3.connect(app.config["DATABASE"])
            g.db.row_factory = sqlite3.Row
        return g.db

    def init_db():
        db = get_db()
        db.execute(
            """
            CREATE TABLE IF NOT EXISTS comments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                message TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        db.commit()

    @app.teardown_appcontext
    def close_db(exception=None):
        db = g.pop("db", None)
        if db is not None:
            db.close()

    with app.app_context():
        init_db()

    @app.route("/")
    def index():
        return render_template(
            "index.html",
            name="",
            message="",
            max_name_length=MAX_NAME_LENGTH,
            max_message_length=MAX_MESSAGE_LENGTH,
        )

    @app.route("/post_comment", methods=["POST"])
    def post_comment():
        name = request.form.get("name", "").strip()
        message = request.form.get("message", "").strip()

        errors = []
        if not name:
            errors.append("Please enter your name.")
        elif len(name) > MAX_NAME_LENGTH:
            errors.append(f"Name must be {MAX_NAME_LENGTH} characters or fewer.")

        if not message:
            errors.append("Please enter a comment message.")
        elif len(message) > MAX_MESSAGE_LENGTH:
            errors.append(f"Message must be {MAX_MESSAGE_LENGTH} characters or fewer.")

        if errors:
            for err in errors:
                flash(err, "error")
            return (
                render_template(
                    "index.html",
                    name=name,
                    message=message,
                    max_name_length=MAX_NAME_LENGTH,
                    max_message_length=MAX_MESSAGE_LENGTH,
                ),
                400,
            )

        created_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        db = get_db()
        db.execute(
            "INSERT INTO comments (name, message, created_at) VALUES (?, ?, ?)",
            (name, message, created_at),
        )
        db.commit()

        flash("Your comment has been posted!", "success")
        return redirect(url_for("board"))

    @app.route("/board")
    def board():
        db = get_db()
        comments = db.execute(
            "SELECT id, name, message, created_at FROM comments ORDER BY id DESC"
        ).fetchall()
        return render_template("board.html", comments=comments)

    @app.errorhandler(404)
    def page_not_found(error):
        return render_template("error.html", code=404, message="Page not found."), 404

    @app.errorhandler(405)
    def method_not_allowed(error):
        return (
            render_template("error.html", code=405, message="Method not allowed."),
            405,
        )

    @app.errorhandler(500)
    def internal_server_error(error):
        return (
            render_template(
                "error.html", code=500, message="An unexpected server error occurred."
            ),
            500,
        )

    return app


app = create_app()


if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")
