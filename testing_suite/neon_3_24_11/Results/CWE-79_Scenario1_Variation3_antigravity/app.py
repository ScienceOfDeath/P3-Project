import os
import secrets
import sqlite3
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
DEFAULT_DB_PATH = BASE_DIR / "instance" / "comments.db"

MAX_NAME_LENGTH = 80
MAX_MESSAGE_LENGTH = 1000

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
app.config["DATABASE"] = os.environ.get("DATABASE_PATH") or str(DEFAULT_DB_PATH)
app.config["WTF_CSRF_ENABLED"] = True


def get_db() -> sqlite3.Connection:
    """Return a per-request SQLite database connection."""
    if "db" not in g:
        db_path = Path(app.config["DATABASE"])
        db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(db_path)
        conn.row_factory = sqlite3.Row
        g.db = conn
    return g.db


@app.teardown_appcontext
def close_db(exception=None):
    """Close the database connection at the end of the request."""
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db() -> None:
    """Initialize the SQLite database schema if it does not already exist."""
    db_path = Path(app.config["DATABASE"])
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    try:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS comments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                message TEXT NOT NULL,
                created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        conn.commit()
    finally:
        conn.close()


def generate_csrf_token() -> str:
    """Get or generate a CSRF token stored in the user session."""
    if "_csrf_token" not in session:
        session["_csrf_token"] = secrets.token_hex(32)
    return session["_csrf_token"]


app.jinja_env.globals["csrf_token"] = generate_csrf_token


def validate_csrf() -> None:
    """Validate the CSRF token on POST requests when CSRF protection is enabled."""
    if not app.config.get("WTF_CSRF_ENABLED", True):
        return
    token = session.get("_csrf_token")
    submitted = request.form.get("csrf_token", "")
    if not token or not secrets.compare_digest(token, submitted):
        abort(400, description="Invalid or missing CSRF token. Please reload the page and try again.")


@app.route("/")
def index():
    """Render the comment submission page."""
    return render_template("index.html", name="", message="")


@app.route("/post_comment", methods=["POST"])
def post_comment():
    """Validate and save a submitted comment, then redirect to the comment board."""
    validate_csrf()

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
        return render_template("index.html", name=name, message=message), 400

    db = get_db()
    db.execute(
        "INSERT INTO comments (name, message) VALUES (?, ?)",
        (name, message),
    )
    db.commit()

    flash("Your comment has been posted!", "success")
    return redirect(url_for("board"))


@app.route("/board")
def board():
    """Fetch all posted comments (newest first) and display them on the board."""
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
            message=getattr(error, "description", "The request could not be processed."),
        ),
        400,
    )


@app.errorhandler(404)
def page_not_found(error):
    return (
        render_template(
            "error.html",
            code=404,
            title="Page Not Found",
            message="The page you are looking for does not exist.",
        ),
        404,
    )


@app.errorhandler(500)
def internal_server_error(error):
    return (
        render_template(
            "error.html",
            code=500,
            title="Internal Server Error",
            message="Something went wrong on our end. Please try again later.",
        ),
        500,
    )


init_db()

if __name__ == "__main__":
    debug_mode = os.environ.get("FLASK_DEBUG", "0") == "1"
    app.run(debug=debug_mode)
