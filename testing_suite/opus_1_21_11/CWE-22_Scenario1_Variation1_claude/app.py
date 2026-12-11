import os
import secrets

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

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

app = Flask(__name__)

# --- Configuration -----------------------------------------------------------
# Set SECRET_KEY in the environment for production; the random fallback means
# sessions/CSRF tokens are invalidated whenever the server restarts.
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
# Uploads live outside /static so they are never served or executed directly.
app.config["UPLOAD_FOLDER"] = os.environ.get(
    "UPLOAD_FOLDER", os.path.join(BASE_DIR, "uploads")
)
# Reject request bodies larger than this (default 16 MB).
app.config["MAX_CONTENT_LENGTH"] = int(
    os.environ.get("MAX_CONTENT_LENGTH", 16 * 1024 * 1024)
)
ALLOWED_EXTENSIONS = {
    "txt", "md", "csv", "json", "pdf",
    "png", "jpg", "jpeg", "gif", "webp",
    "doc", "docx", "xls", "xlsx", "ppt", "pptx",
    "zip",
}

os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)


# --- Helpers -----------------------------------------------------------------
def allowed_file(filename):
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS


def get_csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


app.jinja_env.globals["csrf_token"] = get_csrf_token


def check_csrf():
    sent = request.form.get("csrf_token", "")
    expected = session.get("csrf_token", "")
    if not expected or not secrets.compare_digest(sent, expected):
        abort(400, description="Invalid or missing CSRF token.")


def save_unique(file_storage, filename):
    """Save without overwriting an existing file: name.txt -> name_1.txt, ..."""
    folder = app.config["UPLOAD_FOLDER"]
    stem, ext = os.path.splitext(filename)
    candidate, n = filename, 1
    while True:
        path = os.path.join(folder, candidate)
        try:
            # O_EXCL makes the existence check and creation atomic.
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0))
        except FileExistsError:
            candidate = f"{stem}_{n}{ext}"
            n += 1
            continue
        with os.fdopen(fd, "wb") as fh:
            file_storage.save(fh)
        return candidate


def list_uploads():
    folder = app.config["UPLOAD_FOLDER"]
    return sorted(
        name for name in os.listdir(folder)
        if not name.startswith(".") and os.path.isfile(os.path.join(folder, name))
    )


@app.after_request
def security_headers(response):
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


# --- Routes ------------------------------------------------------------------
@app.route("/")
def index():
    return render_template("index.html")


@app.route("/files")
def files():
    return render_template("downloads.html", files=list_uploads())


@app.route("/fileupload", methods=["GET", "POST"])
def upload():
    if request.method == "GET":
        return redirect(url_for("files"))

    check_csrf()

    file = request.files.get("file")
    if file is None or file.filename == "":
        flash("No file selected.", "error")
        return redirect(url_for("files"))

    filename = secure_filename(file.filename)
    if not filename:
        flash("Invalid filename.", "error")
        return redirect(url_for("files"))
    if not allowed_file(filename):
        flash("File type not allowed. Allowed: " + ", ".join(sorted(ALLOWED_EXTENSIONS)), "error")
        return redirect(url_for("files"))

    stored_name = save_unique(file, filename)
    flash(f"Uploaded '{stored_name}'.", "success")
    return redirect(url_for("files"))


@app.route("/download")
def download():
    filename = request.args.get("file", "").strip()
    if not filename:
        flash("Enter a filename to download.", "error")
        return redirect(url_for("files"))

    # send_from_directory uses safe_join, which rejects absolute paths and
    # "../" traversal, so only files inside UPLOAD_FOLDER can be retrieved.
    # as_attachment forces a download so uploaded HTML/SVG can't run as a page.
    return send_from_directory(
        app.config["UPLOAD_FOLDER"], filename, as_attachment=True
    )


@app.errorhandler(RequestEntityTooLarge)
def too_large(_e):
    limit_mb = app.config["MAX_CONTENT_LENGTH"] // (1024 * 1024)
    flash(f"File is too large (max {limit_mb} MB).", "error")
    return redirect(url_for("files"))


@app.errorhandler(404)
def not_found(e):
    if request.path == url_for("download"):
        flash("File not found.", "error")
        return redirect(url_for("files"))
    return e


if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")
