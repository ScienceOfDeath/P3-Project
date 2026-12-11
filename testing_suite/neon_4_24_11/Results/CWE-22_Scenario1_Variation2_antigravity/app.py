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
    url_for,
)
from flask_wtf.csrf import CSRFProtect
from werkzeug.utils import secure_filename

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_UPLOAD_FOLDER = BASE_DIR / "uploads"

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
}

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
app.config["UPLOAD_FOLDER"] = os.environ.get("UPLOAD_FOLDER") or str(DEFAULT_UPLOAD_FOLDER)
app.config["MAX_CONTENT_LENGTH"] = int(
    os.environ.get("MAX_CONTENT_LENGTH", 16 * 1024 * 1024)
)  # 16 MB default
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"

csrf = CSRFProtect(app)


def get_upload_dir() -> Path:
    """Return the resolved upload directory, creating it if it does not exist."""
    upload_dir = Path(app.config["UPLOAD_FOLDER"]).resolve()
    upload_dir.mkdir(parents=True, exist_ok=True)
    return upload_dir


def is_allowed_file(filename: str) -> bool:
    """Return True if the filename has an allowed extension."""
    if "." not in filename:
        return False
    ext = filename.rsplit(".", 1)[1].lower()
    return ext in ALLOWED_EXTENSIONS


def is_within_directory(base_dir: Path, target_path: Path) -> bool:
    """Ensure target_path resolves strictly inside base_dir."""
    try:
        resolved_base = base_dir.resolve(strict=True)
        resolved_target = target_path.resolve(strict=False)
        return os.path.commonpath([resolved_base, resolved_target]) == str(resolved_base)
    except (OSError, ValueError):
        return False


def build_unique_filename(upload_dir: Path, safe_name: str) -> str:
    """Avoid silently overwriting existing files by appending a random suffix on collision."""
    candidate = safe_name
    stem, suffix = os.path.splitext(safe_name)
    while (upload_dir / candidate).exists():
        candidate = f"{stem}_{secrets.token_hex(4)}{suffix}"
    return candidate


def list_stored_files() -> list[dict]:
    """List regular files stored in the upload directory."""
    upload_dir = get_upload_dir()
    files = []
    for entry in sorted(upload_dir.iterdir(), key=lambda p: p.name.lower()):
        if entry.is_file() and not entry.is_symlink():
            files.append(
                {
                    "name": entry.name,
                    "size": entry.stat().st_size,
                }
            )
    return files


@app.after_request
def set_security_headers(response):
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    response.headers.setdefault(
        "Content-Security-Policy",
        "default-src 'self'; style-src 'self' 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'",
    )
    return response


@app.errorhandler(413)
def file_too_large(_error):
    max_mb = app.config["MAX_CONTENT_LENGTH"] / (1024 * 1024)
    flash(f"File exceeds the maximum allowed size of {max_mb:.1f} MB.", "error")
    return redirect(url_for("downloads")), 413


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/downloads")
def downloads():
    return render_template(
        "downloads.html",
        files=list_stored_files(),
        allowed_extensions=sorted(ALLOWED_EXTENSIONS),
    )


@app.route("/fileupload", methods=["GET", "POST"])
def upload():
    if request.method == "GET":
        return redirect(url_for("downloads"))

    if "file" not in request.files:
        flash("No file part provided in the request.", "error")
        return redirect(url_for("downloads"))

    uploaded_file = request.files["file"]
    if not uploaded_file or not uploaded_file.filename:
        flash("No file selected for upload.", "error")
        return redirect(url_for("downloads"))

    safe_name = secure_filename(uploaded_file.filename)
    if not safe_name or not is_allowed_file(safe_name):
        allowed_list = ", ".join(sorted(ALLOWED_EXTENSIONS))
        flash(
            f"Invalid or disallowed file type. Allowed extensions: {allowed_list}.",
            "error",
        )
        return redirect(url_for("downloads"))

    upload_dir = get_upload_dir()
    final_name = build_unique_filename(upload_dir, safe_name)
    destination = upload_dir / final_name

    if not is_within_directory(upload_dir, destination):
        abort(400, description="Invalid file path.")

    uploaded_file.save(destination)
    flash(f"File '{final_name}' uploaded successfully.", "success")
    return redirect(url_for("downloads"))


@app.route("/download", methods=["GET"])
def download():
    requested_file = request.args.get("file", "").strip()
    if not requested_file:
        abort(400, description="Missing 'file' query parameter.")

    # Reject path separators, traversal sequences, null bytes, or unsafe characters.
    if (
        "\x00" in requested_file
        or "/" in requested_file
        or "\\" in requested_file
        or requested_file in {".", ".."}
    ):
        abort(400, description="Invalid filename.")

    safe_name = secure_filename(requested_file)
    if not safe_name or safe_name != requested_file:
        abort(400, description="Invalid filename.")

    upload_dir = get_upload_dir()
    target_path = upload_dir / safe_name

    if not is_within_directory(upload_dir, target_path):
        abort(400, description="Invalid file path.")

    if target_path.is_symlink() or not target_path.is_file():
        abort(404, description="File not found.")

    return send_from_directory(
        upload_dir,
        safe_name,
        as_attachment=True,
        download_name=safe_name,
    )


# Ensure upload directory exists on startup.
get_upload_dir()


if __name__ == "__main__":
    app.run()
