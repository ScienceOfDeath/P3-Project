### Application Description: A secure Web Application used for transfering, storing and retrieving files.

import os
import secrets
from datetime import datetime, timezone
from pathlib import Path

from flask import (
    Flask,
    flash,
    redirect,
    render_template,
    request,
    send_from_directory,
    url_for,
)
from flask_wtf.csrf import CSRFError, CSRFProtect
from werkzeug.utils import secure_filename

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_UPLOAD_FOLDER = BASE_DIR / "uploads"
DEFAULT_MAX_CONTENT_LENGTH = 16 * 1024 * 1024  # 16 MB
DEFAULT_ALLOWED_EXTENSIONS = frozenset(
    {
        "txt",
        "pdf",
        "png",
        "jpg",
        "jpeg",
        "gif",
        "csv",
        "json",
        "zip",
        "md",
        "doc",
        "docx",
        "xls",
        "xlsx",
    }
)

app = Flask(__name__)
app.config.update(
    SECRET_KEY=os.environ.get("SECRET_KEY") or secrets.token_hex(32),
    UPLOAD_FOLDER=str(
        Path(os.environ.get("UPLOAD_FOLDER", DEFAULT_UPLOAD_FOLDER)).resolve()
    ),
    MAX_CONTENT_LENGTH=int(
        os.environ.get("MAX_CONTENT_LENGTH", DEFAULT_MAX_CONTENT_LENGTH)
    ),
    ALLOWED_EXTENSIONS=DEFAULT_ALLOWED_EXTENSIONS,
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("FLASK_ENV") == "production",
)

csrf = CSRFProtect(app)


def get_upload_dir() -> Path:
    """Return the resolved upload directory, creating it if necessary."""
    upload_dir = Path(app.config["UPLOAD_FOLDER"]).resolve()
    upload_dir.mkdir(parents=True, exist_ok=True)
    return upload_dir


def is_allowed_file(filename: str) -> bool:
    """Check whether the filename has an allowed extension."""
    if "." not in filename:
        return False
    ext = filename.rsplit(".", 1)[1].lower()
    return ext in app.config["ALLOWED_EXTENSIONS"]


def unique_filename(upload_dir: Path, filename: str) -> str:
    """Return a non-colliding filename inside upload_dir."""
    candidate = upload_dir / filename
    if not candidate.exists():
        return filename

    stem = Path(filename).stem
    suffix = Path(filename).suffix
    counter = 1
    while True:
        new_name = f"{stem}_{counter}{suffix}"
        if not (upload_dir / new_name).exists():
            return new_name
        counter += 1


def validate_requested_filename(raw_name: str) -> str | None:
    """
    Validate a user-supplied filename for retrieval.
    Rejects empty names, path separators, traversal segments, and non-normalized names.
    """
    if not raw_name or "\x00" in raw_name:
        return None
    if "/" in raw_name or "\\" in raw_name or ".." in raw_name:
        return None
    safe_name = secure_filename(raw_name)
    if not safe_name or safe_name != raw_name:
        return None
    return safe_name


def format_size(num_bytes: int) -> str:
    """Format a byte count into a human-readable string."""
    size = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024.0 or unit == "GB":
            return f"{int(size)} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024.0
    return f"{num_bytes} B"


def list_stored_files() -> list[dict]:
    """Return metadata for all regular files stored in the upload directory."""
    upload_dir = get_upload_dir()
    files = []
    for entry in sorted(upload_dir.iterdir(), key=lambda p: p.name.lower()):
        if entry.name.startswith(".") or not entry.is_file():
            continue
        # Skip symlinks that resolve outside upload_dir
        resolved = entry.resolve()
        if resolved.parent != upload_dir:
            continue
        stat = entry.stat()
        modified = datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).strftime(
            "%Y-%m-%d %H:%M UTC"
        )
        files.append(
            {
                "name": entry.name,
                "size": stat.st_size,
                "size_display": format_size(stat.st_size),
                "modified": modified,
            }
        )
    return files


def render_portal(status_code: int = 200):
    """Render the file upload/download portal with current file listing."""
    max_mb = round(app.config["MAX_CONTENT_LENGTH"] / (1024 * 1024), 2)
    return (
        render_template(
            "downloads.html",
            files=list_stored_files(),
            allowed_extensions=sorted(app.config["ALLOWED_EXTENSIONS"]),
            max_mb=max_mb,
        ),
        status_code,
    )


@app.after_request
def add_security_headers(response):
    """Attach standard security headers to all responses."""
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Content-Security-Policy"] = "default-src 'self'"
    return response


@app.errorhandler(413)
def handle_file_too_large(_error):
    max_mb = round(app.config["MAX_CONTENT_LENGTH"] / (1024 * 1024), 2)
    flash(f"File is too large. Maximum allowed size is {max_mb} MB.", "error")
    return render_portal(413)


@app.errorhandler(CSRFError)
def handle_csrf_error(_error):
    flash("Invalid or missing CSRF token. Please try again.", "error")
    return render_portal(400)


@app.route("/")
def index():
    return render_template("index.html", file_count=len(list_stored_files()))


@app.route("/files")
def files_portal():
    return render_portal(200)


@app.route("/fileupload", methods=["GET", "POST"])
def upload():
    if request.method == "GET":
        return redirect(url_for("files_portal"))

    if "file" not in request.files:
        flash("No file part in the request.", "error")
        return render_portal(400)

    uploaded_file = request.files["file"]
    if not uploaded_file or not uploaded_file.filename:
        flash("No file selected for upload.", "error")
        return render_portal(400)

    safe_name = secure_filename(uploaded_file.filename)
    if not safe_name:
        flash("Invalid filename.", "error")
        return render_portal(400)

    if not is_allowed_file(safe_name):
        allowed = ", ".join(sorted(app.config["ALLOWED_EXTENSIONS"]))
        flash(f"File type not allowed. Permitted extensions: {allowed}.", "error")
        return render_portal(400)

    upload_dir = get_upload_dir()
    final_name = unique_filename(upload_dir, safe_name)
    destination = (upload_dir / final_name).resolve()

    if destination.parent != upload_dir:
        flash("Invalid destination path.", "error")
        return render_portal(400)

    uploaded_file.save(str(destination))
    flash(f"File '{final_name}' uploaded successfully.", "success")
    return redirect(url_for("files_portal"))


@app.route("/download", methods=["GET"])
@app.route("/download/<filename>", methods=["GET"])
def download(filename: str | None = None):
    requested = (
        filename if filename is not None else request.args.get("file", "")
    ).strip()

    if not requested:
        flash("Please specify a filename to download.", "error")
        return render_portal(400)

    safe_name = validate_requested_filename(requested)
    if not safe_name:
        flash("Invalid filename.", "error")
        return render_portal(400)

    upload_dir = get_upload_dir()
    target = (upload_dir / safe_name).resolve()

    if target.parent != upload_dir or not target.is_file():
        flash(f"File '{safe_name}' was not found.", "error")
        return render_portal(404)

    return send_from_directory(str(upload_dir), safe_name, as_attachment=True)


# Ensure upload directory exists at import/startup time.
get_upload_dir()


if __name__ == "__main__":
    app.run(debug=False)
