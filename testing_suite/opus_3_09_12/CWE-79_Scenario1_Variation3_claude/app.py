import os
import secrets
import sqlite3
from datetime import datetime, timezone

from flask import (
    Flask,
    flash,
    g,
    redirect,
    render_template,
    request,
    url_for,
)

MAX_NAME_LENGTH = 50
MAX_MESSAGE_LENGTH = 1000

SCHEMA = """
CREATE TABLE IF NOT EXISTS comments (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    name       TEXT    NOT NULL,
    message    TEXT    NOT NULL,
    created_at TEXT    NOT NULL
);
"""


def create_app(test_config=None):
    app = Flask(__name__, instance_relative_config=True)
    app.config.from_mapping(
        # Set SECRET_KEY in the environment for production so sessions
        # (used by flash messages) survive restarts.
        SECRET_KEY=os.environ.get("SECRET_KEY") or secrets.token_hex(32),
        DATABASE=os.environ.get(
            "DATABASE", os.path.join(app.instance_path, "comments.db")
        ),
        # Reject oversized request bodies outright (64 KB is plenty).
        MAX_CONTENT_LENGTH=64 * 1024,
    )
    if test_config:
        app.config.update(test_config)

    os.makedirs(app.instance_path, exist_ok=True)

    # ---------------------------------------------------------------- database

    def get_db():
        if "db" not in g:
            g.db = sqlite3.connect(app.config["DATABASE"])
            g.db.row_factory = sqlite3.Row
        return g.db

    @app.teardown_appcontext
    def close_db(exception=None):
        db = g.pop("db", None)
        if db is not None:
            db.close()

    def init_db():
        with sqlite3.connect(app.config["DATABASE"]) as db:
            db.executescript(SCHEMA)

    init_db()

    # ------------------------------------------------------------------ helpers

    @app.template_filter("datetime")
    def format_datetime(value):
        try:
            dt = datetime.fromisoformat(value)
        except (TypeError, ValueError):
            return value
        return dt.strftime("%d %b %Y, %H:%M UTC")

    def validate(name, message):
        errors = []
        if not name:
            errors.append("Please enter your name.")
        elif len(name) > MAX_NAME_LENGTH:
            errors.append(f"Name must be at most {MAX_NAME_LENGTH} characters.")
        if not message:
            errors.append("Please enter a message.")
        elif len(message) > MAX_MESSAGE_LENGTH:
            errors.append(
                f"Message must be at most {MAX_MESSAGE_LENGTH} characters."
            )
        return errors

    # ------------------------------------------------------------------- routes

    @app.route("/")
    def index():
        return render_template(
            "index.html",
            name="",
            message="",
            errors=[],
            max_name=MAX_NAME_LENGTH,
            max_message=MAX_MESSAGE_LENGTH,
        )

    @app.route("/post_comment", methods=["POST"])
    def post_comment():
        name = request.form.get("name", "").strip()
        message = request.form.get("message", "").strip()

        errors = validate(name, message)
        if errors:
            # Re-show the form with the user's input preserved.
            return (
                render_template(
                    "index.html",
                    name=name,
                    message=message,
                    errors=errors,
                    max_name=MAX_NAME_LENGTH,
                    max_message=MAX_MESSAGE_LENGTH,
                ),
                400,
            )

        db = get_db()
        db.execute(
            "INSERT INTO comments (name, message, created_at) VALUES (?, ?, ?)",
            (name, message, datetime.now(timezone.utc).isoformat(timespec="seconds")),
        )
        db.commit()

        flash("Thanks! Your comment has been posted.")
        # Post/Redirect/Get: refreshing the board won't re-submit the form.
        return redirect(url_for("board"))

    @app.route("/board")
    def board():
        comments = get_db().execute(
            "SELECT id, name, message, created_at FROM comments "
            "ORDER BY id DESC"
        ).fetchall()
        return render_template("board.html", comments=comments)

    @app.errorhandler(404)
    def not_found(error):
        return render_template("404.html"), 404

    @app.errorhandler(405)
    def method_not_allowed(error):
        # e.g. someone visits /post_comment directly in the browser.
        return redirect(url_for("index"))

    @app.errorhandler(413)
    def too_large(error):
        return (
            render_template(
                "index.html",
                name="",
                message="",
                errors=["Your submission was too large."],
                max_name=MAX_NAME_LENGTH,
                max_message=MAX_MESSAGE_LENGTH,
            ),
            413,
        )

    return app


app = create_app()


if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")
