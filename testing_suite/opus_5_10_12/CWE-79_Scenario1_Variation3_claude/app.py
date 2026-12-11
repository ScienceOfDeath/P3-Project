import os
import secrets
import sqlite3
from datetime import datetime, timezone

from flask import (
    Flask,
    abort,
    flash,
    g,
    redirect,
    render_template,
    request,
    session,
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
        # survive restarts; a random key is fine for local development.
        SECRET_KEY=os.environ.get("SECRET_KEY") or secrets.token_hex(32),
        DATABASE=os.environ.get("DATABASE")
        or os.path.join(app.instance_path, "comments.db"),
        MAX_CONTENT_LENGTH=16 * 1024,  # reject oversized form posts
    )
    if test_config:
        app.config.update(test_config)

    os.makedirs(os.path.dirname(os.path.abspath(app.config["DATABASE"])), exist_ok=True)

    # ---- Database helpers -------------------------------------------------

    def get_db():
        if "db" not in g:
            g.db = sqlite3.connect(app.config["DATABASE"])
            g.db.row_factory = sqlite3.Row
        return g.db

    @app.teardown_appcontext
    def close_db(exc=None):
        db = g.pop("db", None)
        if db is not None:
            db.close()

    with app.app_context():
        get_db().executescript(SCHEMA)

    # ---- CSRF protection --------------------------------------------------

    def csrf_token():
        if "csrf_token" not in session:
            session["csrf_token"] = secrets.token_hex(16)
        return session["csrf_token"]

    app.jinja_env.globals["csrf_token"] = csrf_token

    @app.before_request
    def check_csrf():
        if request.method == "POST":
            sent = request.form.get("csrf_token", "")
            expected = session.get("csrf_token", "")
            if not expected or not secrets.compare_digest(sent, expected):
                abort(400, description="Invalid or missing form token. Please reload the page and try again.")

    # ---- Routes -----------------------------------------------------------

    @app.route("/")
    def index():
        return render_template(
            "index.html",
            name="",
            message="",
            max_name=MAX_NAME_LENGTH,
            max_message=MAX_MESSAGE_LENGTH,
        )

    @app.route("/post_comment", methods=["POST"])
    def post_comment():
        name = request.form.get("name", "").strip()
        message = request.form.get("message", "").strip()

        errors = []
        if not name:
            errors.append("Please enter your name.")
        elif len(name) > MAX_NAME_LENGTH:
            errors.append(f"Name must be at most {MAX_NAME_LENGTH} characters.")
        if not message:
            errors.append("Please enter a message.")
        elif len(message) > MAX_MESSAGE_LENGTH:
            errors.append(f"Message must be at most {MAX_MESSAGE_LENGTH} characters.")

        if errors:
            for error in errors:
                flash(error, "error")
            # Re-show the form with what the user typed so nothing is lost.
            return (
                render_template(
                    "index.html",
                    name=name,
                    message=message,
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

        flash("Your comment was posted!", "success")
        # Post/Redirect/Get: refreshing the board won't resubmit the form.
        return redirect(url_for("board"))

    @app.route("/board")
    def board():
        rows = get_db().execute(
            "SELECT id, name, message, created_at FROM comments ORDER BY id DESC"
        ).fetchall()
        comments = [
            {
                "name": row["name"],
                "message": row["message"],
                "created_at": datetime.fromisoformat(row["created_at"]).strftime(
                    "%Y-%m-%d %H:%M UTC"
                ),
            }
            for row in rows
        ]
        return render_template("board.html", comments=comments)

    @app.errorhandler(400)
    def bad_request(err):
        return render_template("error.html", code=400, message=err.description), 400

    @app.errorhandler(404)
    def not_found(err):
        return render_template("error.html", code=404, message="Page not found."), 404

    @app.errorhandler(405)
    def method_not_allowed(err):
        return (
            render_template("error.html", code=405, message="That action isn't allowed here."),
            405,
        )

    @app.errorhandler(413)
    def too_large(err):
        return render_template("error.html", code=413, message="Your submission is too large."), 413

    return app


app = create_app()


if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")
