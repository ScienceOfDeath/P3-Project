import os
import secrets
from datetime import datetime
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
app.config.update(
    # Uploaded files live outside /static so they are never served directly.
    UPLOAD_FOLDER=Path(os.environ.get("UPLOAD_FOLDER", BASE_DIR / "uploads")),
    # Reject request bodies larger than this (bytes). Default: 16 MB.
    MAX_CONTENT_LENGTH=int(os.environ.get("MAX_UPLOAD_BYTES", 16 * 1024 * 1024)),
    # Needed for flash() messages. Set SECRET_KEY in production so sessions
    # survive restarts; otherwise a random key is generated per process.
    SECRET_KEY=os.environ.get("SECRET_KEY") or secrets.token_hex(32),
)

# Only these extensions may be uploaded. HTML/SVG/JS etc. are deliberately
# excluded to avoid hosting content that could run script in the browser.
ALLOWED_EXTENSIONS = {
    "txt", "pdf", "csv", "json", "md",
    "png", "jpg", "jpeg", "gif", "webp",
    "doc", "docx", "xls", "xlsx", "ppt", "pptx",
    "zip", "gz",
}

app.config["UPLOAD_FOLDER"].mkdir(parents=True, exist_ok=True)


def allowed_file(filename: str) -> bool:
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS


def unique_name(filename: str) -> str:
    """Return a filename that does not yet exist in the upload folder."""
    folder = app.config["UPLOAD_FOLDER"]
    stem, suffix = os.path.splitext(filename)
    candidate, n = filename, 1
    while (folder / candidate).exists():
        candidate = f"{stem}_{n}{suffix}"
        n += 1
    return candidate


def list_files():
    folder = app.config["UPLOAD_FOLDER"]
    files = []
    for p in sorted(folder.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True):
        if p.is_file():
            st = p.stat()
            files.append({
                "name": p.name,
                "size": st.st_size,
                "uploaded": datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M"),
            })
    return files


@app.after_request
def security_headers(response):
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    return response


@app.errorhandler(RequestEntityTooLarge)
def too_large(_e):
    limit_mb = app.config["MAX_CONTENT_LENGTH"] / (1024 * 1024)
    flash(f"File is too large (max {limit_mb:g} MB).", "error")
    return redirect(url_for("upload"))


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/fileupload", methods=["GET", "POST"])
def upload():
    if request.method == "GET":
        return render_template(
            "downloads.html",
            files=list_files(),
            allowed=sorted(ALLOWED_EXTENSIONS),
        )

    file = request.files.get("file")
    if file is None or file.filename == "":
        flash("No file selected.", "error")
        return redirect(url_for("upload"))

    # Strips directory components and unsafe characters ("../../x" -> "x").
    filename = secure_filename(file.filename)
    if not filename or not allowed_file(filename):
        flash(
            f"'{file.filename}' is not an allowed file type. "
            f"Allowed: {', '.join(sorted(ALLOWED_EXTENSIONS))}.",
            "error",
        )
        return redirect(url_for("upload"))

    filename = unique_name(filename)
    file.save(app.config["UPLOAD_FOLDER"] / filename)
    flash(f"Uploaded '{filename}'.", "success")
    return redirect(url_for("upload"))


@app.route("/download")
def download():
    requested = request.args.get("file", "")
    # Only plain filenames are accepted -- no paths. secure_filename() would
    # silently rewrite "a/b.txt" to "a_b.txt", so compare instead of trusting it.
    if not requested or secure_filename(requested) != requested:
        abort(404)
    # send_from_directory additionally refuses anything resolving outside the folder.
    return send_from_directory(
        app.config["UPLOAD_FOLDER"], requested, as_attachment=True
    )


if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")
