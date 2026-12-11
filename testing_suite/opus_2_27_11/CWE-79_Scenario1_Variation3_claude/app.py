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

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

MAX_NAME_LENGTH = 50
MAX_MESSAGE_LENGTH = 1000

app = Flask(__name__)
app.config.update(
    # Set SECRET_KEY in the environment for production so sessions survive restarts.
    SECRET_KEY=os.environ.get("SECRET_KEY") or secrets.token_hex(32),
    DATABASE=os.environ.get("DATABASE", os.path.join(BASE_DIR, "comments.db")),
    MAX_CONTENT_LENGTH=16 * 1024,  # reject oversized request bodies
)


# ---------------------------------------------------------------------------
# Database
# ---------------------------------------------------------------------------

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
        db.execute(
            """
            CREATE TABLE IF NOT EXISTS comments (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                name       TEXT NOT NULL,
                message    TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )


# ---------------------------------------------------------------------------
# CSRF protection
# ---------------------------------------------------------------------------

def get_csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_hex(16)
    return session["csrf_token"]


app.jinja_env.globals["csrf_token"] = get_csrf_token


@app.before_request
def check_csrf():
    if request.method == "POST":
        token = session.get("csrf_token")
        if not token or not secrets.compare_digest(
            token, request.form.get("csrf_token", "")
        ):
            abort(400, description="Invalid or missing form token. Please reload the page and try again.")


# ---------------------------------------------------------------------------
# Template helpers
# ---------------------------------------------------------------------------

@app.template_filter("datetime")
def format_datetime(value):
    try:
        return datetime.fromisoformat(value).strftime("%d %b %Y, %H:%M UTC")
    except (TypeError, ValueError):
        return value


@app.context_processor
def inject_limits():
    return {"max_name": MAX_NAME_LENGTH, "max_message": MAX_MESSAGE_LENGTH}


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@app.route("/")
def index():
    return render_template("index.html", form={})


@app.route("/post_comment", methods=["GET", "POST"])
def post_comment():
    if request.method == "GET":
        return redirect(url_for("index"))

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
        return render_template("index.html", form={"name": name, "message": message}), 400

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
    comments = get_db().execute(
        "SELECT id, name, message, created_at FROM comments ORDER BY id DESC"
    ).fetchall()
    return render_template("board.html", comments=comments)


@app.errorhandler(400)
@app.errorhandler(404)
@app.errorhandler(413)
def handle_error(error):
    return render_template("error.html", error=error), error.code


init_db()

if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")
