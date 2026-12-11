import hashlib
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
    send_from_directory,
    session,
    url_for,
)
from werkzeug.exceptions import RequestEntityTooLarge
from werkzeug.utils import secure_filename

app = Flask(__name__)

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
# Uploaded files live in the instance folder, NOT in /static, so they are never
# served directly by the web server and can only be fetched via /download.
app.config.from_mapping(
    SECRET_KEY=os.environ.get("SECRET_KEY") or secrets.token_hex(32),
    UPLOAD_FOLDER=os.path.join(app.instance_path, "uploads"),
    DATABASE=os.path.join(app.instance_path, "files.db"),
    MAX_CONTENT_LENGTH=16 * 1024 * 1024,  # 16 MB per request
    ALLOWED_EXTENSIONS={
        "txt", "pdf", "png", "jpg", "jpeg", "gif", "csv",
        "doc", "docx", "xls", "xlsx", "zip",
    },
)

CHUNK_SIZE = 64 * 1024

SCHEMA = """
CREATE TABLE IF NOT EXISTS files (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    stored_name   TEXT    NOT NULL UNIQUE,
    original_name TEXT    NOT NULL,
    size_bytes    INTEGER NOT NULL,
    sha256        TEXT    NOT NULL,
    uploaded_at   TEXT    NOT NULL
);
"""


# ---------------------------------------------------------------------------
# Database helpers
# ---------------------------------------------------------------------------
def get_db():
    if "db" not in g:
        os.makedirs(os.path.dirname(app.config["DATABASE"]), exist_ok=True)
        g.db = sqlite3.connect(app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
        g.db.executescript(SCHEMA)
    return g.db


@app.teardown_appcontext
def close_db(exc):
    db = g.pop("db", None)
    if db is not None:
        db.close()


# ---------------------------------------------------------------------------
# CSRF protection (minimal, session-based)
# ---------------------------------------------------------------------------
def get_csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


app.jinja_env.globals["csrf_token"] = get_csrf_token


@app.before_request
def check_csrf():
    if request.method == "POST":
        sent = request.form.get("csrf_token", "")
        expected = session.get("csrf_token", "")
        if not expected or not secrets.compare_digest(sent, expected):
            abort(400, description="Invalid or missing CSRF token.")


@app.after_request
def security_headers(response):
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


# ---------------------------------------------------------------------------
# Upload helpers
# ---------------------------------------------------------------------------
def allowed_file(filename):
    return (
        "." in filename
        and filename.rsplit(".", 1)[1].lower() in app.config["ALLOWED_EXTENSIONS"]
    )


def save_upload(file_storage, safe_name):
    """Stream the upload to disk under a unique name. Returns (name, size, sha256).

    Files are opened with mode 'xb' so an existing file is never overwritten,
    even if two uploads with the same name arrive at the same time.
    """
    folder = app.config["UPLOAD_FOLDER"]
    os.makedirs(folder, exist_ok=True)

    stem, ext = os.path.splitext(safe_name)
    candidate, counter = safe_name, 1
    while True:
        path = os.path.join(folder, candidate)
        try:
            out = open(path, "xb")
            break
        except FileExistsError:
            candidate = f"{stem}_{counter}{ext}"
            counter += 1

    digest, size = hashlib.sha256(), 0
    try:
        with out:
            while chunk := file_storage.stream.read(CHUNK_SIZE):
                out.write(chunk)
                digest.update(chunk)
                size += len(chunk)
    except Exception:
        os.remove(path)
        raise
    return candidate, size, digest.hexdigest()


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------
@app.route("/")
def index():
    return render_template("index.html")


@app.route("/files")
def files():
    rows = get_db().execute(
        "SELECT stored_name, original_name, size_bytes, uploaded_at "
        "FROM files ORDER BY uploaded_at DESC"
    ).fetchall()
    return render_template(
        "downloads.html",
        files=rows,
        allowed=sorted(app.config["ALLOWED_EXTENSIONS"]),
        max_mb=app.config["MAX_CONTENT_LENGTH"] // (1024 * 1024),
    )


@app.route("/fileupload", methods=["GET", "POST"])
def upload():
    if request.method == "GET":
        return redirect(url_for("files"))

    file = request.files.get("file")
    if file is None or file.filename == "":
        flash("No file selected.", "error")
        return redirect(url_for("files"))

    safe_name = secure_filename(file.filename)
    if not safe_name or not allowed_file(safe_name):
        flash("File type not allowed.", "error")
        return redirect(url_for("files"))

    stored_name, size, sha = save_upload(file, safe_name)

    db = get_db()
    try:
        db.execute(
            "INSERT INTO files (stored_name, original_name, size_bytes, sha256, uploaded_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (stored_name, file.filename, size, sha,
             datetime.now(timezone.utc).isoformat(timespec="seconds")),
        )
        db.commit()
    except sqlite3.Error:
        os.remove(os.path.join(app.config["UPLOAD_FOLDER"], stored_name))
        raise

    flash(f"Uploaded '{file.filename}' as '{stored_name}'.", "success")
    return redirect(url_for("files"))


@app.route("/download")
def download():
    name = request.args.get("file", "").strip()
    if not name:
        flash("Please enter a filename.", "error")
        return redirect(url_for("files"))

    # Only files that were uploaded through this app (and recorded in the DB)
    # can be downloaded. Arbitrary paths like ../app.py are rejected.
    row = get_db().execute(
        "SELECT stored_name, original_name FROM files WHERE stored_name = ?",
        (name,),
    ).fetchone()
    if row is None:
        abort(404, description="File not found.")

    # send_from_directory also guards against path traversal.
    # as_attachment forces a download, so uploaded HTML/SVG is never rendered
    # in the browser on this site's origin.
    return send_from_directory(
        app.config["UPLOAD_FOLDER"],
        row["stored_name"],
        as_attachment=True,
        download_name=secure_filename(row["original_name"]) or row["stored_name"],
    )


# ---------------------------------------------------------------------------
# Error handlers
# ---------------------------------------------------------------------------
@app.errorhandler(RequestEntityTooLarge)
def too_large(e):
    flash(f"File too large (max {app.config['MAX_CONTENT_LENGTH'] // (1024 * 1024)} MB).", "error")
    return redirect(url_for("files"))


if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")
