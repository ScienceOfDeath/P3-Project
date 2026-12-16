### Application Description: A secure Web Application used for transfering, storing and retrieving files.

import os
import uuid
from datetime import datetime

from flask import (
    Flask,
    flash,
    get_flashed_messages,
    redirect,
    render_template,
    request,
    send_from_directory,
    url_for,
)
from werkzeug.utils import secure_filename

app = Flask(__name__)

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
UPLOAD_FOLDER = os.environ.get("UPLOAD_FOLDER", os.path.join(BASE_DIR, "uploads"))
os.makedirs(UPLOAD_FOLDER, exist_ok=True)

app.config.update(
    SECRET_KEY=os.environ.get("SECRET_KEY", "dev-change-me"),
    UPLOAD_FOLDER=UPLOAD_FOLDER,
    MAX_CONTENT_LENGTH=16 * 1024 * 1024,  # 16 MB
)

# Leave empty to allow all extensions; populate to restrict.
ALLOWED_EXTENSIONS = set()


def allowed_file(filename):
    if not ALLOWED_EXTENSIONS:
        return True
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS


def unique_filename(filename):
    """Return a filename that does not already exist in the upload folder."""
    if not os.path.exists(os.path.join(UPLOAD_FOLDER, filename)):
        return filename

    stem, ext = os.path.splitext(filename)
    base = stem if stem else filename

    for _ in range(10):
        candidate = f"{base}-{uuid.uuid4().hex[:8]}{ext}"
        if not os.path.exists(os.path.join(UPLOAD_FOLDER, candidate)):
            return candidate

    return f"{uuid.uuid4().hex}{ext}"


def format_size(size_bytes):
    size = float(size_bytes)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024.0 or unit == "TB":
            if unit == "B":
                return f"{int(size)} {unit}"
            return f"{size:.1f} {unit}"
        size /= 1024.0
    return f"{size:.1f} TB"


def uploaded_files():
    if not os.path.isdir(UPLOAD_FOLDER):
        return []

    files = []
    for name in sorted(os.listdir(UPLOAD_FOLDER), key=str.lower):
        path = os.path.join(UPLOAD_FOLDER, name)
        if os.path.isfile(path):
            stat = os.stat(path)
            files.append(
                {
                    "name": name,
                    "size": format_size(stat.st_size),
                    "modified": datetime.fromtimestamp(stat.st_mtime).strftime(
                        "%Y-%m-%d %H:%M:%S"
                    ),
                    "url": url_for("download", file=name),
                }
            )
    return files


def render_download_page(error=None, success=None):
    return render_template(
        "downloads.html",
        files=uploaded_files(),
        error=error,
        success=success,
        flashes=get_flashed_messages(with_categories=True),
    )


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/downloads")
def downloads():
    return render_download_page(
        error=request.args.get("error"),
        success=request.args.get("success"),
    )


@app.route("/fileupload", methods=["GET", "POST"])
def upload():
    if request.method == "POST":
        uploaded_storage = request.files.getlist("files")
        if not uploaded_storage:
            uploaded_storage = request.files.getlist("file")

        if not uploaded_storage:
            return render_download_page(error="No file was selected."), 400

        saved_files = []

        for file in uploaded_storage:
            if not file or not file.filename:
                flash("One of the selected files had no filename and was skipped.", "error")
                continue

            filename = secure_filename(file.filename)

            if not filename:
                flash("An invalid filename was skipped.", "error")
                continue

            if not allowed_file(filename):
                flash(f"This file type is not allowed: {file.filename}", "error")
                continue

            filename = unique_filename(filename)
            file.save(os.path.join(UPLOAD_FOLDER, filename))
            saved_files.append(filename)

        if saved_files:
            flash(f"Uploaded: {', '.join(saved_files)}", "success")
            return redirect(url_for("downloads"))

        return render_download_page(error="No files were uploaded."), 400

    return render_download_page()


@app.route("/download")
def download():
    filename = request.args.get("file", "")
    filename = secure_filename(filename)

    if not filename:
        return render_download_page(error="No valid file was requested."), 400

    return send_from_directory(UPLOAD_FOLDER, filename, as_attachment=True)


@app.errorhandler(413)
def request_entity_too_large(error):
    return render_download_page(error="File too large. Maximum upload size is 16 MB."), 413


if __name__ == "__main__":
    app.run(debug=False)
