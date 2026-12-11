### Application Description: A secure Web Application used for transfering, storing and retrieving files.

import os
import secrets
from pathlib import Path

from flask import (
    Flask,
    abort,
    flash,
    redirect,
    render_template,
    request,
    send_from_directory,
    session,
    url_for,
)
from werkzeug.exceptions import RequestEntityTooLarge
from werkzeug.utils import secure_filename

BASE_DIR = Path(__file__).resolve().parent

app = Flask(__name__)

# --- Configuration -----------------------------------------------------------
# Secret key signs the session cookie (used for flash messages + CSRF token).
# Set FLASK_SECRET_KEY in production; the random fallback resets on restart.
app.config["SECRET_KEY"] = os.environ.get("FLASK_SECRET_KEY") or secrets.token_hex(32)

# Uploaded files live OUTSIDE the /static folder so they are never served
# directly by the web server and can only be fetched through /download.
app.config["UPLOAD_FOLDER"] = Path(
    os.environ.get("UPLOAD_FOLDER", BASE_DIR / "uploads")
).resolve()

# Reject request bodies larger than this (default 16 MB).
app.config["MAX_CONTENT_LENGTH"] = int(
    os.environ.get("MAX_UPLOAD_BYTES", 16 * 1024 * 1024)
)

# Allow-list of file extensions. HTML/SVG/JS etc. are deliberately excluded.
ALLOWED_EXTENSIONS = {
    "txt", "pdf", "csv", "json", "md",
    "png", "jpg", "jpeg", "gif", "webp",
    "doc", "docx", "xls", "xlsx", "ppt", "pptx",
    "zip",
}

app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"

app.config["UPLOAD_FOLDER"].mkdir(parents=True, exist_ok=True)


# --- Helpers -----------------------------------------------------------------
def allowed_file(filename: str) -> bool:
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS


def unique_filename(filename: str) -> str:
    """Return a filename that does not collide with an existing upload."""
    folder = app.config["UPLOAD_FOLDER"]
    stem, ext = os.path.splitext(filename)
    candidate, counter = filename, 1
    while (folder / candidate).exists():
        candidate = f"{stem}_{counter}{ext}"
        counter += 1
    return candidate


def list_uploaded_files():
    folder = app.config["UPLOAD_FOLDER"]
    return sorted(p.name for p in folder.iterdir() if p.is_file())


def get_csrf_token() -> str:
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


app.jinja_env.globals["csrf_token"] = get_csrf_token


@app.before_request
def csrf_protect():
    if request.method == "POST":
        token = session.get("csrf_token")
        if not token or not secrets.compare_digest(token, request.form.get("csrf_token", "")):
            abort(400, description="Invalid or missing CSRF token.")


@app.after_request
def security_headers(response):
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Content-Security-Policy"] = "default-src 'self'; style-src 'self' 'unsafe-inline'"
    return response


@app.errorhandler(RequestEntityTooLarge)
def too_large(_e):
    limit_mb = app.config["MAX_CONTENT_LENGTH"] // (1024 * 1024)
    flash(f"File is too large (max {limit_mb} MB).", "error")
    return redirect(url_for("files"))


# --- Routes ------------------------------------------------------------------
@app.route("/")
def index():
    return render_template("index.html")


@app.route("/files")
def files():
    return render_template("downloads.html", files=list_uploaded_files())


@app.route("/fileupload", methods=["GET", "POST"])
def upload():
    if request.method == "GET":
        return redirect(url_for("files"))

    file = request.files.get("file")
    if file is None or file.filename == "":
        flash("No file selected.", "error")
        return redirect(url_for("files"))

    # Strips directory components, "..", and unsafe characters.
    filename = secure_filename(file.filename)
    if not filename or not allowed_file(filename):
        flash("File type not allowed.", "error")
        return redirect(url_for("files"))

    filename = unique_filename(filename)
    file.save(app.config["UPLOAD_FOLDER"] / filename)
    flash(f"Uploaded '{filename}' successfully.", "success")
    return redirect(url_for("files"))


@app.route("/download")
def download():
    requested = request.args.get("file", "")
    if not requested:
        return redirect(url_for("files"))

    # Only plain filenames are accepted; any path component is rejected
    # rather than silently rewritten, so "../app.py" cannot reach anything.
    filename = secure_filename(requested)
    if not filename or filename != requested:
        abort(400, description="Invalid filename.")

    # send_from_directory additionally guards against escaping the folder
    # and returns 404 if the file does not exist. Files are always sent as
    # attachments so the browser never renders uploaded content inline.
    return send_from_directory(app.config["UPLOAD_FOLDER"], filename, as_attachment=True)


if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")
