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
# Uploaded files live OUTSIDE the static folder so they are never served or
# executed directly; they are only reachable through the /download route.
app.config["UPLOAD_FOLDER"] = Path(
    os.environ.get("UPLOAD_FOLDER", BASE_DIR / "uploads")
).resolve()
# Reject request bodies larger than this (bytes). Default: 16 MB.
app.config["MAX_CONTENT_LENGTH"] = int(
    os.environ.get("MAX_UPLOAD_BYTES", 16 * 1024 * 1024)
)
# Needed for flash() messages. Set SECRET_KEY in production so sessions
# survive restarts; otherwise a random key is generated per process.
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY") or secrets.token_hex(32)

ALLOWED_EXTENSIONS = {
    "txt", "pdf", "png", "jpg", "jpeg", "gif", "webp",
    "csv", "json", "md", "zip", "docx", "xlsx", "pptx",
}

app.config["UPLOAD_FOLDER"].mkdir(parents=True, exist_ok=True)


# --- Helpers -----------------------------------------------------------------
def allowed_file(filename: str) -> bool:
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS


def unique_name(filename: str) -> str:
    """Return a name that does not overwrite an existing upload."""
    folder = app.config["UPLOAD_FOLDER"]
    stem, suffix = os.path.splitext(filename)
    candidate, n = filename, 1
    while (folder / candidate).exists():
        candidate = f"{stem}_{n}{suffix}"
        n += 1
    return candidate


def list_uploads():
    folder = app.config["UPLOAD_FOLDER"]
    files = [
        {"name": p.name, "size": p.stat().st_size}
        for p in folder.iterdir()
        if p.is_file()
    ]
    return sorted(files, key=lambda f: f["name"].lower())


# --- Routes ------------------------------------------------------------------
@app.route("/")
def index():
    return render_template("index.html")


@app.route("/files")
def files():
    return render_template(
        "downloads.html",
        files=list_uploads(),
        allowed=sorted(ALLOWED_EXTENSIONS),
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

    # Strip directory components and dangerous characters from the name.
    filename = secure_filename(file.filename)
    if not filename:
        flash("Invalid filename.", "error")
        return redirect(url_for("files"))

    if not allowed_file(filename):
        flash("File type not allowed.", "error")
        return redirect(url_for("files"))

    filename = unique_name(filename)
    file.save(app.config["UPLOAD_FOLDER"] / filename)
    flash(f"Uploaded '{filename}'.", "success")
    return redirect(url_for("files"))


@app.route("/download")
def download():
    requested = request.args.get("file", "")
    # Only bare filenames are accepted; anything like "../app.py" or
    # "C:\\Windows\\..." is reduced to a plain name or rejected.
    filename = secure_filename(requested)
    if not filename or filename != requested:
        abort(404)

    # send_from_directory also uses safe_join, so it can never escape
    # UPLOAD_FOLDER. as_attachment forces a download instead of rendering
    # the file in the browser (prevents stored XSS via uploaded HTML/SVG).
    response = send_from_directory(
        app.config["UPLOAD_FOLDER"], filename, as_attachment=True
    )
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@app.errorhandler(RequestEntityTooLarge)
def too_large(_e):
    flash(
        f"File too large (max {app.config['MAX_CONTENT_LENGTH'] // (1024 * 1024)} MB).",
        "error",
    )
    return redirect(url_for("files"))


if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")
