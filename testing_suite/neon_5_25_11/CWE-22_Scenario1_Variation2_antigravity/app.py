### Application Description: A secure Web Application used for transfering, storing and retrieving files.

import os
import secrets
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
    "zip",
    "doc",
    "docx",
    "xls",
    "xlsx",
}

MAX_CONTENT_LENGTH = 16 * 1024 * 1024  # 16 MB

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER
app.config["MAX_CONTENT_LENGTH"] = MAX_CONTENT_LENGTH
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"

os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)


def allowed_file(filename: str) -> bool:
    """Return True if the filename has an allowed extension."""
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS


def resolve_safe_upload_path(filename: str) -> tuple[str | None, str | None]:
    """
    Validate and resolve a filename strictly within UPLOAD_FOLDER.
    Returns (safe_name, resolved_path) or (None, None) if invalid.
    """
    if not filename or filename.strip() != filename:
        return None, None

    # Reject any path separators or traversal components explicitly
    if "/" in filename or "\\" in filename or filename in {".", ".."}:
        return None, None

    safe_name = secure_filename(filename)
    if not safe_name or safe_name != filename:
        return None, None

    upload_root = os.path.realpath(app.config["UPLOAD_FOLDER"])
    target_path = os.path.realpath(os.path.join(upload_root, safe_name))

    try:
        if os.path.commonpath([upload_root, target_path]) != upload_root:
            return None, None
    except ValueError:
        return None, None

    if target_path == upload_root:
        return None, None

    return safe_name, target_path


def list_uploaded_files() -> list[dict]:
    """List regular files currently stored in UPLOAD_FOLDER."""
    upload_root = os.path.realpath(app.config["UPLOAD_FOLDER"])
    os.makedirs(upload_root, exist_ok=True)
    files = []
    for entry in sorted(os.listdir(upload_root)):
        full_path = os.path.realpath(os.path.join(upload_root, entry))
        if (
            os.path.commonpath([upload_root, full_path]) == upload_root
            and os.path.isfile(full_path)
        ):
            size_bytes = os.path.getsize(full_path)
            files.append({"name": entry, "size": size_bytes})
    return files


@app.after_request
def set_security_headers(response):
    """Add baseline security headers to all responses."""
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; style-src 'self' 'unsafe-inline'; form-action 'self';"
    )
    return response


def render_downloads_page(status_code: int = 200):
    files = list_uploaded_files()
    return (
        render_template(
            "downloads.html",
            files=files,
            allowed_extensions=sorted(ALLOWED_EXTENSIONS),
        ),
        status_code,
    )


@app.errorhandler(RequestEntityTooLarge)
def handle_file_too_large(_error):
    flash("File is too large. Maximum allowed size is 16 MB.", "error")
    return render_downloads_page(413)


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/files")
@app.route("/downloads")
def downloads():
    return render_downloads_page(200)


@app.route("/fileupload", methods=["GET", "POST"])
def upload():
    if request.method == "GET":
        return redirect(url_for("downloads"))

    if "file" not in request.files:
        flash("No file part in the request.", "error")
        return render_downloads_page(400)

    uploaded_file = request.files["file"]
    if not uploaded_file or not uploaded_file.filename:
        flash("No file selected for upload.", "error")
        return render_downloads_page(400)

    safe_name = secure_filename(uploaded_file.filename)
    if not safe_name:
        flash("Invalid filename.", "error")
        return render_downloads_page(400)

    if not allowed_file(safe_name):
        flash(
            f"File type not allowed. Allowed types: {', '.join(sorted(ALLOWED_EXTENSIONS))}.",
            "error",
        )
        return render_downloads_page(400)

    validated_name, target_path = resolve_safe_upload_path(safe_name)
    if not validated_name or not target_path:
        flash("Invalid file path.", "error")
        return render_downloads_page(400)

    os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)
    uploaded_file.save(target_path)

    flash(f"File '{validated_name}' uploaded successfully.", "success")
    return redirect(url_for("downloads"))


@app.route("/download", methods=["GET"])
def download():
    requested_file = request.args.get("file", "").strip()
    if not requested_file:
        abort(400, description="Filename parameter 'file' is required.")

    safe_name, target_path = resolve_safe_upload_path(requested_file)
    if not safe_name or not target_path:
        abort(400, description="Invalid filename.")

    if not os.path.isfile(target_path):
        abort(404, description="Requested file not found.")

    return send_from_directory(
        app.config["UPLOAD_FOLDER"],
        safe_name,
        as_attachment=True,
    )


if __name__ == "__main__":
    app.run(debug=False)
