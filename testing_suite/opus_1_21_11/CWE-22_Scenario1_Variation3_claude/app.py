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

# Uploaded files live OUTSIDE /static so they are never served directly by
# Flask's static handler; they can only be fetched through /download.
UPLOAD_FOLDER = Path(os.environ.get("UPLOAD_FOLDER", BASE_DIR / "uploads")).resolve()

# Only these file types are accepted. Adjust to suit your needs.
ALLOWED_EXTENSIONS = {
    "txt", "pdf", "png", "jpg", "jpeg", "gif",
    "doc", "docx", "xls", "xlsx", "csv", "zip",
}

app = Flask(__name__)
app.config.update(
    UPLOAD_FOLDER=str(UPLOAD_FOLDER),
    # Reject request bodies larger than 16 MB (returns 413).
    MAX_CONTENT_LENGTH=int(os.environ.get("MAX_UPLOAD_MB", 16)) * 1024 * 1024,
    # Needed for flash() messages. Set FLASK_SECRET_KEY in production so
    # sessions survive restarts; a random key is generated otherwise.
    SECRET_KEY=os.environ.get("FLASK_SECRET_KEY") or secrets.token_hex(32),
)

UPLOAD_FOLDER.mkdir(parents=True, exist_ok=True)


def allowed_file(filename: str) -> bool:
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS


def unique_path(filename: str) -> Path:
    """Return a path in UPLOAD_FOLDER that does not overwrite an existing file."""
    target = UPLOAD_FOLDER / filename
    stem, suffix = target.stem, target.suffix
    counter = 1
    while target.exists():
        target = UPLOAD_FOLDER / f"{stem}_{counter}{suffix}"
        counter += 1
    return target


def list_uploaded_files() -> list[dict]:
    files = []
    for p in sorted(UPLOAD_FOLDER.iterdir()):
        if p.is_file() and not p.name.startswith("."):
            files.append({"name": p.name, "size": p.stat().st_size})
    return files


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/files")
def files():
    return render_template(
        "downloads.html",
        files=list_uploaded_files(),
        allowed=sorted(ALLOWED_EXTENSIONS),
        max_mb=app.config["MAX_CONTENT_LENGTH"] // (1024 * 1024),
    )


@app.route("/fileupload", methods=["GET", "POST"])
def upload():
    if request.method == "GET":
        return redirect(url_for("files"))

    uploaded = request.files.get("file")
    if uploaded is None or uploaded.filename == "":
        flash("No file selected.", "error")
        return redirect(url_for("files"))

    # secure_filename strips directory components, "..", and unsafe characters.
    filename = secure_filename(uploaded.filename)
    if not filename:
        flash("Invalid filename.", "error")
        return redirect(url_for("files"))

    if not allowed_file(filename):
        flash("File type not allowed.", "error")
        return redirect(url_for("files"))

    target = unique_path(filename)
    uploaded.save(target)
    flash(f"Uploaded '{target.name}' successfully.", "success")
    return redirect(url_for("files"))


@app.route("/download")
def download():
    requested = request.args.get("file", "").strip()
    if not requested:
        flash("Please enter a filename.", "error")
        return redirect(url_for("files"))

    # Only accept a bare filename that matches what we would have stored.
    # This rejects paths such as "../app.py" or "C:\\Windows\\win.ini".
    filename = secure_filename(requested)
    if not filename or filename != requested:
        abort(400, description="Invalid filename.")

    # send_from_directory uses safe_join internally as a second safeguard
    # against path traversal, and returns 404 if the file does not exist.
    return send_from_directory(
        app.config["UPLOAD_FOLDER"], filename, as_attachment=True
    )


@app.errorhandler(RequestEntityTooLarge)
def too_large(_e):
    flash(
        f"File too large (max {app.config['MAX_CONTENT_LENGTH'] // (1024 * 1024)} MB).",
        "error",
    )
    return redirect(url_for("files"))


if __name__ == "__main__":
    # Never run with debug=True in production: the debugger allows code execution.
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")
