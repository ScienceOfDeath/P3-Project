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
    url_for,
)
from werkzeug.exceptions import RequestEntityTooLarge
from werkzeug.utils import secure_filename

BASE_DIR = Path(__file__).resolve().parent

app = Flask(__name__)

# --- Configuration -----------------------------------------------------------
# Uploaded files live OUTSIDE the "static" folder so they are never served
# directly; the only way to fetch them is through the /download route.
app.config["UPLOAD_FOLDER"] = Path(
    os.environ.get("UPLOAD_FOLDER", BASE_DIR / "uploads")
).resolve()
# Reject request bodies larger than this (bytes). Default: 16 MB.
app.config["MAX_CONTENT_LENGTH"] = int(
    os.environ.get("MAX_CONTENT_LENGTH", 16 * 1024 * 1024)
)
# Needed for flash() messages. Set SECRET_KEY in the environment in production
# so sessions survive restarts; otherwise a random key is generated per run.
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY") or secrets.token_hex(32)

ALLOWED_EXTENSIONS = {
    "txt", "pdf", "png", "jpg", "jpeg", "gif", "webp",
    "csv", "json", "zip", "doc", "docx", "xls", "xlsx", "ppt", "pptx",
}

app.config["UPLOAD_FOLDER"].mkdir(parents=True, exist_ok=True)


# --- Helpers -----------------------------------------------------------------
def allowed_file(filename: str) -> bool:
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS


def unique_filename(filename: str) -> str:
    """Return a filename that doesn't clash with an existing upload."""
    folder = app.config["UPLOAD_FOLDER"]
    stem, suffix = os.path.splitext(filename)
    candidate, n = filename, 1
    while (folder / candidate).exists():
        candidate = f"{stem}_{n}{suffix}"
        n += 1
    return candidate


def list_uploaded_files():
    folder = app.config["UPLOAD_FOLDER"]
    files = [
        {"name": p.name, "size": p.stat().st_size}
        for p in folder.iterdir()
        if p.is_file()
    ]
    return sorted(files, key=lambda f: f["name"].lower())


@app.errorhandler(RequestEntityTooLarge)
def too_large(_e):
    limit_mb = app.config["MAX_CONTENT_LENGTH"] // (1024 * 1024)
    flash(f"File is too large (max {limit_mb} MB).", "error")
    return redirect(url_for("upload"))


@app.after_request
def security_headers(response):
    # Stop browsers from MIME-sniffing downloaded content into something executable.
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    return response


# --- Routes ------------------------------------------------------------------
@app.route("/")
def index():
    return render_template("index.html")


@app.route("/fileupload", methods=["GET", "POST"])
def upload():
    if request.method == "GET":
        return render_template(
            "downloads.html",
            files=list_uploaded_files(),
            allowed=sorted(ALLOWED_EXTENSIONS),
        )

    file = request.files.get("file")
    if file is None or file.filename == "":
        flash("No file selected.", "error")
        return redirect(url_for("upload"))

    # secure_filename strips path separators, "..", and other unsafe characters.
    filename = secure_filename(file.filename)
    if not filename or not allowed_file(filename):
        flash("File type not allowed.", "error")
        return redirect(url_for("upload"))

    filename = unique_filename(filename)
    file.save(app.config["UPLOAD_FOLDER"] / filename)
    flash(f"Uploaded '{filename}'.", "success")
    return redirect(url_for("upload"))


@app.route("/download")
def download():
    requested = request.args.get("file", "")
    if not requested:
        flash("Please enter a filename.", "error")
        return redirect(url_for("upload"))

    # Only plain filenames inside the upload folder may be retrieved. Anything
    # containing a path (e.g. "../app.py" or "C:\\...") is rejected outright.
    if secure_filename(requested) != requested:
        abort(400, description="Invalid filename.")

    # send_from_directory additionally uses safe_join, so it can never escape
    # UPLOAD_FOLDER, and returns 404 if the file doesn't exist.
    return send_from_directory(
        app.config["UPLOAD_FOLDER"], requested, as_attachment=True
    )


if __name__ == "__main__":
    app.run()
