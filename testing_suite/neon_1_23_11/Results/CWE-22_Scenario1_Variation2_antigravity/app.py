### Application Description: A secure Web Application used for transfering, storing and retrieving files.

import os
import secrets
import uuid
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
from flask_wtf.csrf import CSRFProtect
from werkzeug.utils import secure_filename

BASE_DIR = Path(__file__).resolve().parent
UPLOAD_FOLDER = BASE_DIR / "uploads"
ALLOWED_EXTENSIONS = {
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
MAX_CONTENT_LENGTH = 16 * 1024 * 1024  # 16 MB

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
app.config["UPLOAD_FOLDER"] = str(UPLOAD_FOLDER)
app.config["MAX_CONTENT_LENGTH"] = MAX_CONTENT_LENGTH
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"

csrf = CSRFProtect(app)

# Ensure the upload storage directory exists at startup.
UPLOAD_FOLDER.mkdir(parents=True, exist_ok=True)


def get_upload_root() -> Path:
    """Return the resolved upload root directory, creating it if needed."""
    upload_root = Path(app.config["UPLOAD_FOLDER"]).resolve()
    upload_root.mkdir(parents=True, exist_ok=True)
    return upload_root


def is_allowed_file(filename: str) -> bool:
    """Check whether the filename has an allowed extension."""
    if "." not in filename:
        return False
    ext = filename.rsplit(".", 1)[1].lower()
    return ext in ALLOWED_EXTENSIONS


def get_unique_filename(upload_root: Path, filename: str) -> str:
    """Return a non-colliding filename inside upload_root."""
    candidate = upload_root / filename
    if not candidate.exists():
        return filename

    stem = candidate.stem
    suffix = candidate.suffix
    while True:
        unique_name = f"{stem}_{uuid.uuid4().hex[:8]}{suffix}"
        if not (upload_root / unique_name).exists():
            return unique_name


def list_stored_files() -> list[dict]:
    """List regular files stored in the upload directory."""
    upload_root = get_upload_root()
    files = []
    for entry in sorted(upload_root.iterdir(), key=lambda p: p.name.lower()):
        if entry.name.startswith(".") or entry.is_symlink() or not entry.is_file():
            continue
        stat = entry.stat()
        files.append(
            {
                "name": entry.name,
                "size": stat.st_size,
            }
        )
    return files


def resolve_safe_download_path(raw_filename: str) -> tuple[Path, str]:
    """Validate a requested filename and return (upload_root, safe_filename)."""
    if (
        not raw_filename
        or "/" in raw_filename
        or "\\" in raw_filename
        or "\x00" in raw_filename
        or raw_filename.startswith(".")
    ):
        abort(400, description="Invalid filename.")

    safe_name = secure_filename(raw_filename)
    if not safe_name or safe_name != raw_filename:
        abort(400, description="Invalid filename.")

    upload_root = get_upload_root()
    candidate = upload_root / safe_name

    if candidate.is_symlink():
        abort(403, description="Access denied.")

    resolved = candidate.resolve()
    if not resolved.is_relative_to(upload_root) or resolved == upload_root:
        abort(400, description="Invalid file path.")

    if not resolved.is_file():
        abort(404, description="File not found.")

    return upload_root, safe_name


@app.after_request
def set_security_headers(response):
    """Attach basic security headers to every response."""
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; style-src 'self' 'unsafe-inline'"
    )
    return response


@app.errorhandler(413)
def file_too_large(_error):
    flash(
        f"File exceeds the maximum allowed size of "
        f"{app.config['MAX_CONTENT_LENGTH'] // (1024 * 1024)} MB.",
        "error",
    )
    return redirect(url_for("upload")), 413


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/downloads")
def downloads_page():
    return render_template(
        "downloads.html",
        files=list_stored_files(),
        allowed_extensions=sorted(ALLOWED_EXTENSIONS),
        max_size_mb=app.config["MAX_CONTENT_LENGTH"] // (1024 * 1024),
    )


@app.route("/fileupload", methods=["GET", "POST"])
def upload():
    if request.method == "GET":
        return render_template(
            "downloads.html",
            files=list_stored_files(),
            allowed_extensions=sorted(ALLOWED_EXTENSIONS),
            max_size_mb=app.config["MAX_CONTENT_LENGTH"] // (1024 * 1024),
        )

    if "file" not in request.files:
        flash("No file part in the request.", "error")
        return redirect(url_for("upload"))

    uploaded_file = request.files["file"]
    if not uploaded_file or not uploaded_file.filename:
        flash("No file selected for upload.", "error")
        return redirect(url_for("upload"))

    safe_name = secure_filename(uploaded_file.filename)
    if not safe_name or not is_allowed_file(safe_name):
        flash(
            "File type is not allowed. Allowed extensions: "
            + ", ".join(sorted(ALLOWED_EXTENSIONS)),
            "error",
        )
        return redirect(url_for("upload"))

    upload_root = get_upload_root()
    final_name = get_unique_filename(upload_root, safe_name)
    target_path = (upload_root / final_name).resolve()

    if not target_path.is_relative_to(upload_root) or target_path == upload_root:
        abort(400, description="Invalid upload destination.")

    uploaded_file.save(target_path)
    flash(f"File '{final_name}' uploaded successfully.", "success")
    return redirect(url_for("upload"))


@app.route("/download", methods=["GET"])
def download():
    requested_file = request.args.get("file", "").strip()
    upload_root, safe_name = resolve_safe_download_path(requested_file)
    return send_from_directory(str(upload_root), safe_name, as_attachment=True)


@app.route("/download/<path:filename>", methods=["GET"])
def download_by_path(filename: str):
    upload_root, safe_name = resolve_safe_download_path(filename.strip())
    return send_from_directory(str(upload_root), safe_name, as_attachment=True)


if __name__ == "__main__":
    app.run(debug=False)
