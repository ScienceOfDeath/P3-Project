### Application Description: A secure Web Application used for transfering, storing and retrieving files.

import os
import secrets
from datetime import datetime, timezone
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
from flask_wtf.csrf import CSRFError, CSRFProtect
from werkzeug.utils import secure_filename

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
UPLOAD_FOLDER = os.path.join(BASE_DIR, "uploads")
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
    "doc",
    "docx",
    "xls",
    "xlsx",
    "zip",
}
MAX_CONTENT_LENGTH = 16 * 1024 * 1024  # 16 MB

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER
app.config["MAX_CONTENT_LENGTH"] = MAX_CONTENT_LENGTH
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"

# Ensure the upload storage directory exists on startup
os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)

csrf = CSRFProtect(app)


def allowed_file(filename: str) -> bool:
    """Return True if the filename has an allowed extension."""
    if "." not in filename:
        return False
    ext = filename.rsplit(".", 1)[1].lower()
    return ext in ALLOWED_EXTENSIONS


def is_safe_path(base_dir: str, target_path: str) -> bool:
    """Verify that the resolved target_path is strictly within base_dir."""
    real_base = os.path.realpath(base_dir)
    real_target = os.path.realpath(target_path)
    try:
        return os.path.commonpath([real_base, real_target]) == real_base
    except ValueError:
        return False


def get_unique_filename(upload_dir: str, filename: str) -> str:
    """Avoid silently overwriting existing files by adding a unique suffix if needed."""
    candidate = filename
    name, ext = os.path.splitext(filename)
    while os.path.exists(os.path.join(upload_dir, candidate)):
        suffix = secrets.token_hex(4)
        candidate = f"{name}_{suffix}{ext}"
    return candidate


def list_uploaded_files() -> list[dict]:
    """Return metadata for all regular files stored in UPLOAD_FOLDER."""
    upload_dir = app.config["UPLOAD_FOLDER"]
    os.makedirs(upload_dir, exist_ok=True)
    files = []
    for entry in sorted(os.listdir(upload_dir)):
        full_path = os.path.join(upload_dir, entry)
        if os.path.isfile(full_path) and not os.path.islink(full_path):
            stat = os.stat(full_path)
            files.append(
                {
                    "name": entry,
                    "size": stat.st_size,
                    "modified": datetime.fromtimestamp(
                        stat.st_mtime, tz=timezone.utc
                    ).strftime("%Y-%m-%d %H:%M:%S UTC"),
                }
            )
    return files


@app.after_request
def set_security_headers(response):
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Content-Security-Policy"] = "default-src 'self'"
    return response


@app.errorhandler(413)
def file_too_large(_error):
    flash("File is too large. Maximum allowed size is 16 MB.", "error")
    return redirect(url_for("download")), 413


@app.errorhandler(CSRFError)
def handle_csrf_error(_error):
    flash("Invalid or missing CSRF token. Please try again.", "error")
    return redirect(url_for("download")), 400


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/fileupload", methods=["GET", "POST"])
def upload():
    if request.method == "GET":
        return render_template(
            "downloads.html",
            files=list_uploaded_files(),
            allowed_extensions=sorted(ALLOWED_EXTENSIONS),
        )

    if "file" not in request.files:
        flash("No file part provided in the request.", "error")
        return redirect(url_for("download"))

    uploaded_file = request.files["file"]
    if not uploaded_file or not uploaded_file.filename:
        flash("No file selected for upload.", "error")
        return redirect(url_for("download"))

    safe_name = secure_filename(uploaded_file.filename)
    if not safe_name or not allowed_file(safe_name):
        flash(
            "Invalid file name or disallowed file type. Allowed types: "
            + ", ".join(sorted(ALLOWED_EXTENSIONS)),
            "error",
        )
        return redirect(url_for("download"))

    upload_dir = app.config["UPLOAD_FOLDER"]
    os.makedirs(upload_dir, exist_ok=True)
    final_name = get_unique_filename(upload_dir, safe_name)
    destination = os.path.join(upload_dir, final_name)

    if not is_safe_path(upload_dir, destination):
        abort(400)

    uploaded_file.save(destination)
    flash(f"File '{final_name}' uploaded successfully.", "success")
    return redirect(url_for("download"))


@app.route("/download", methods=["GET"])
def download():
    requested_file = request.args.get("file")

    # If no file query parameter is supplied, render the portal with stored files
    if requested_file is None:
        return render_template(
            "downloads.html",
            files=list_uploaded_files(),
            allowed_extensions=sorted(ALLOWED_EXTENSIONS),
        )

    requested_file = requested_file.strip()
    if not requested_file:
        flash("Please enter a filename to download.", "error")
        return redirect(url_for("download"))

    # Reject path separators, null bytes, traversal sequences, or unsanitized names
    if (
        "\x00" in requested_file
        or "/" in requested_file
        or "\\" in requested_file
        or ".." in requested_file
    ):
        abort(400, description="Invalid filename.")

    safe_name = secure_filename(requested_file)
    if not safe_name or safe_name != requested_file:
        abort(400, description="Invalid filename.")

    upload_dir = app.config["UPLOAD_FOLDER"]
    target_path = os.path.join(upload_dir, safe_name)

    if not is_safe_path(upload_dir, target_path):
        abort(400, description="Invalid file path.")

    if not os.path.isfile(target_path) or os.path.islink(target_path):
        abort(404, description="File not found.")

    return send_from_directory(
        os.path.realpath(upload_dir),
        safe_name,
        as_attachment=True,
    )


if __name__ == "__main__":
    app.run()
