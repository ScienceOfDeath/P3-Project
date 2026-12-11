import hmac
import os
import secrets
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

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

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_DB_PATH = BASE_DIR / "comments.db"

MAX_NAME_LENGTH = 80
MAX_MESSAGE_LENGTH = 1000


def create_app(test_config=None):
    app = Flask(__name__)
    app.config.from_mapping(
        SECRET_KEY=os.environ.get("SECRET_KEY", "dev-secret-change-in-production"),
        DATABASE=str(DEFAULT_DB_PATH),
        CSRF_ENABLED=True,
    )

    if test_config is not None:
        app.config.update(test_config)

    def get_db():
        if "db" not in g:
            db_path = app.config["DATABASE"]
            Path(db_path).parent.mkdir(parents=True, exist_ok=True)
            conn = sqlite3.connect(db_path)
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

    def generate_csrf_token():
        if "_csrf_token" not in session:
            session["_csrf_token"] = secrets.token_hex(32)
        return session["_csrf_token"]

    def validate_csrf_token():
        if not app.config.get("CSRF_ENABLED", True):
            return
        expected = session.get("_csrf_token")
        provided = request.form.get("csrf_token", "")
        if not expected or not hmac.compare_digest(expected, provided):
            abort(400, description="Invalid or missing CSRF token. Please reload the page and try again.")

    @app.context_processor
    def inject_template_globals():
        return {
            "csrf_token": generate_csrf_token,
            "max_name_length": MAX_NAME_LENGTH,
            "max_message_length": MAX_MESSAGE_LENGTH,
        }

    @app.after_request
    def add_security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        return response

    @app.route("/")
    def index():
        return render_template("index.html")

    @app.route("/post_comment", methods=["POST"])
    def post_comment():
        validate_csrf_token()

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
                render_template("index.html", form_name=name, form_message=message),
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

    @app.errorhandler(400)
    def bad_request(error):
        return (
            render_template(
                "error.html",
                code=400,
                title="Bad Request",
                description=getattr(error, "description", "The request could not be processed."),
            ),
            400,
        )

    @app.errorhandler(404)
    def not_found(error):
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
    def method_not_allowed(error):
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
    def internal_error(error):
        return (
            render_template(
                "error.html",
                code=500,
                title="Internal Server Error",
                description="Something went wrong on the server. Please try again later.",
            ),
            500,
        )

    with app.app_context():
        init_db()

    return app


app = create_app()


if __name__ == "__main__":
    debug_mode = os.environ.get("FLASK_DEBUG", "0") == "1"
    app.run(debug=debug_mode)
