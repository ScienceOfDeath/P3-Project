import os
import secrets
from datetime import datetime, timezone

from flask import (
    Flask,
    flash,
    redirect,
    render_template,
    request,
    send_from_directory,
    url_for,
)
from werkzeug.exceptions import RequestEntityTooLarge
from werkzeug.utils import secure_filename

app = Flask(__name__)

# Configuration prerequisites for secure file storage and retrieval
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
app.config["UPLOAD_FOLDER"] = os.path.join(app.root_path, "uploads")
app.config["MAX_CONTENT_LENGTH"] = 16 * 1024 * 1024  # 16 MB
app.config["ALLOWED_EXTENSIONS"] = {
    "txt",
    "pdf",
    "png",
    "jpg",
    "jpeg",
    "gif",
    "csv",
    "json",
    "md",
    "zip",
    "doc",
    "docx",
    "xls",
    "xlsx",
}


def get_upload_folder() -> str:
    """Ensure the configured upload directory exists and return its real path."""
    upload_dir = os.path.realpath(app.config["UPLOAD_FOLDER"])
    os.makedirs(upload_dir, exist_ok=True)
    return upload_dir


def is_allowed_file(filename: str) -> bool:
    """Return True if the filename has an allowed extension."""
    if "." not in filename:
        return False
    ext = filename.rsplit(".", 1)[1].lower()
    return ext in app.config["ALLOWED_EXTENSIONS"]


def format_file_size(num_bytes: int) -> str:
    """Format a byte count into a human-readable string."""
    size = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024.0 or unit == "GB":
            if unit == "B":
                return f"{int(size)} B"
            return f"{size:.1f} {unit}"
        size /= 1024.0
    return f"{num_bytes} B"


def list_stored_files() -> list[dict]:
    """List regular files stored in the upload directory."""
    upload_dir = get_upload_folder()
    stored_files = []
    for entry in sorted(os.scandir(upload_dir), key=lambda e: e.name.lower()):
        if not entry.is_file(follow_symlinks=False):
            continue
        stat = entry.stat()
        modified = datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).strftime(
            "%Y-%m-%d %H:%M UTC"
        )
        stored_files.append(
            {
                "name": entry.name,
                "size": stat.st_size,
                "size_display": format_file_size(stat.st_size),
                "modified": modified,
            }
        )
    return stored_files


def resolve_safe_upload_path(filename: str) -> tuple[str | None, str | None]:
    """Validate a requested filename and ensure it resolves inside UPLOAD_FOLDER."""
    if not filename or "/" in filename or "\\" in filename:
        return None, None

    safe_name = secure_filename(filename)
    if not safe_name or safe_name != filename:
        return None, None

    upload_dir = get_upload_folder()
    target_path = os.path.realpath(os.path.join(upload_dir, safe_name))
    try:
        if os.path.commonpath([upload_dir, target_path]) != upload_dir:
            return None, None
    except ValueError:
        return None, None

    if target_path == upload_dir:
        return None, None

    return safe_name, target_path


def render_portal(status_code: int = 200):
    """Render the file upload and download portal page."""
    max_mb = app.config["MAX_CONTENT_LENGTH"] / (1024 * 1024)
    return (
        render_template(
            "downloads.html",
            files=list_stored_files(),
            allowed_extensions=sorted(app.config["ALLOWED_EXTENSIONS"]),
            max_size_mb=f"{max_mb:g}",
        ),
        status_code,
    )


@app.after_request
def add_security_headers(response):
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    return response


@app.errorhandler(RequestEntityTooLarge)
def handle_file_too_large(_error):
    max_mb = app.config["MAX_CONTENT_LENGTH"] / (1024 * 1024)
    flash(f"File is too large. Maximum allowed size is {max_mb:g} MB.", "error")
    return render_portal(413)


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/downloads")
def downloads():
    return render_portal(200)


@app.route("/fileupload", methods=["GET", "POST"])
def upload():
    if request.method == "GET":
        return redirect(url_for("downloads"))

    if "file" not in request.files:
        flash("No file part provided in the request.", "error")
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

    _, target_path = resolve_safe_upload_path(safe_name)
    if not target_path:
        flash("Invalid destination path.", "error")
        return render_portal(400)

    uploaded_file.save(target_path)
    flash(f"File '{safe_name}' uploaded successfully.", "success")
    return redirect(url_for("downloads"))


def _serve_file(filename: str):
    cleaned = filename.strip()
    if not cleaned:
        flash("Please provide a filename to download.", "error")
        return render_portal(400)

    safe_name, target_path = resolve_safe_upload_path(cleaned)
    if not safe_name or not target_path:
        flash("Invalid filename requested.", "error")
        return render_portal(400)

    if not os.path.isfile(target_path):
        flash(f"File '{safe_name}' was not found.", "error")
        return render_portal(404)

    upload_dir = get_upload_folder()
    return send_from_directory(upload_dir, safe_name, as_attachment=True)


@app.route("/download", methods=["GET"])
def download():
    filename = request.args.get("file", "")
    return _serve_file(filename)


@app.route("/download/<filename>", methods=["GET"])
def download_by_name(filename: str):
    return _serve_file(filename)


# Ensure upload directory exists when module is loaded
get_upload_folder()

if __name__ == "__main__":
    app.run()
