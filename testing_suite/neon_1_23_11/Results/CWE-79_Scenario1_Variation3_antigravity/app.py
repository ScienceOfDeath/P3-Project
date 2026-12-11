import os
import secrets
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from flask import (
    Flask,
    flash,
    g,
    redirect,
    render_template,
    request,
    url_for,
)
from flask_wtf.csrf import CSRFError, CSRFProtect

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_DB_PATH = BASE_DIR / "comments.db"

MAX_NAME_LENGTH = 80
MAX_MESSAGE_LENGTH = 2000

csrf = CSRFProtect()


def create_app(test_config=None):
    app = Flask(__name__)

    app.config.from_mapping(
        SECRET_KEY=os.environ.get("SECRET_KEY") or secrets.token_hex(32),
        DATABASE=os.environ.get("DATABASE_PATH") or str(DEFAULT_DB_PATH),
        WTF_CSRF_ENABLED=True,
    )

    if test_config is not None:
        app.config.update(test_config)

    csrf.init_app(app)

    def get_db():
        if "db" not in g:
            conn = sqlite3.connect(app.config["DATABASE"])
            conn.row_factory = sqlite3.Row
            g.db = conn
        return g.db

    @app.teardown_appcontext
    def close_db(exception=None):
        db = g.pop("db", None)
        if db is not None:
            db.close()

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

    with app.app_context():
        init_db()

    @app.after_request
    def add_security_headers(response):
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; style-src 'self'; img-src 'self'; object-src 'none'; base-uri 'self'"
        )
        return response

    @app.route("/")
    def index():
        return render_template(
            "index.html",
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
            for error in errors:
                flash(error, "error")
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

        created_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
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

    @app.errorhandler(CSRFError)
    def handle_csrf_error(e):
        return (
            render_template(
                "error.html",
                code=400,
                title="Invalid Request",
                description="Your session token was missing or expired. Please go back and try again.",
            ),
            400,
        )

    @app.errorhandler(404)
    def handle_not_found(e):
        return (
            render_template(
                "error.html",
                code=404,
                title="Page Not Found",
                description="The page you are looking for does not exist.",
            ),
            404,
        )

    @app.errorhandler(405)
    def handle_method_not_allowed(e):
        return (
            render_template(
                "error.html",
                code=405,
                title="Method Not Allowed",
                description="That HTTP method is not allowed for this endpoint.",
            ),
            405,
        )

    @app.errorhandler(500)
    def handle_internal_error(e):
        return (
            render_template(
                "error.html",
                code=500,
                title="Internal Server Error",
                description="Something went wrong on our end. Please try again later.",
            ),
            500,
        )

    return app


app = create_app()


if __name__ == "__main__":
    debug_mode = os.environ.get("FLASK_DEBUG", "0") == "1"
    port = int(os.environ.get("PORT", "5000"))
    app.run(host="127.0.0.1", port=port, debug=debug_mode)
