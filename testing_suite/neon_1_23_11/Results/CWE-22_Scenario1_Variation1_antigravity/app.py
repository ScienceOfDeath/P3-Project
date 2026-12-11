import os
import secrets
from flask import (
    Flask,
    flash,
    redirect,
    render_template,
    request,
    send_from_directory,
    url_for,
)
from flask_wtf.csrf import CSRFProtect
from werkzeug.utils import secure_filename

app = Flask(__name__)

# Configuration prerequisites
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
app.config["UPLOAD_FOLDER"] = os.path.join(app.root_path, "uploads")
app.config["MAX_CONTENT_LENGTH"] = 16 * 1024 * 1024  # 16 MB max upload size

ALLOWED_EXTENSIONS = {
    "txt",
    "pdf",
    "png",
    "jpg",
    "jpeg",
    "gif",
    "webp",
    "csv",
    "json",
    "xml",
    "md",
    "zip",
    "doc",
    "docx",
    "xls",
    "xlsx",
}

csrf = CSRFProtect(app)

# Ensure the upload storage directory exists
os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)


def allowed_file(filename: str) -> bool:
    """Return True if the filename has an allowed extension."""
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS


def resolve_safe_upload_path(filename: str) -> tuple[str, str] | None:
    """
    Validate a filename and resolve its canonical path inside UPLOAD_FOLDER.
    Returns (safe_name, resolved_path) if valid and confined to UPLOAD_FOLDER, else None.
    """
    if not filename or "/" in filename or "\\" in filename or "\x00" in filename:
        return None

    safe_name = secure_filename(filename)
    if not safe_name or safe_name != filename:
        return None

    upload_root = os.path.realpath(app.config["UPLOAD_FOLDER"])
    target_path = os.path.realpath(os.path.join(upload_root, safe_name))

    try:
        if os.path.commonpath([upload_root, target_path]) != upload_root:
            return None
    except ValueError:
        return None

    if target_path == upload_root:
        return None

    return safe_name, target_path


def list_uploaded_files() -> list[dict]:
    """Return sorted metadata for regular files stored in UPLOAD_FOLDER."""
    upload_root = os.path.realpath(app.config["UPLOAD_FOLDER"])
    os.makedirs(upload_root, exist_ok=True)
    files = []
    for entry in sorted(os.listdir(upload_root)):
        if entry.startswith("."):
            continue
        full_path = os.path.join(upload_root, entry)
        if os.path.isfile(full_path):
            files.append(
                {
                    "name": entry,
                    "size": os.path.getsize(full_path),
                }
            )
    return files


def render_portal(status_code: int = 200):
    return (
        render_template(
            "downloads.html",
            files=list_uploaded_files(),
            allowed_extensions=sorted(ALLOWED_EXTENSIONS),
            max_mb=app.config["MAX_CONTENT_LENGTH"] // (1024 * 1024),
        ),
        status_code,
    )


@app.after_request
def add_security_headers(response):
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    return response


@app.errorhandler(413)
def request_entity_too_large(_error):
    max_mb = app.config["MAX_CONTENT_LENGTH"] // (1024 * 1024)
    flash(f"File is too large. Maximum allowed size is {max_mb} MB.", "error")
    return render_portal(413)


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/fileupload", methods=["GET", "POST"])
def upload():
    if request.method == "GET":
        return render_portal(200)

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

    if not allowed_file(safe_name):
        flash(
            f"File type not allowed. Allowed types: {', '.join(sorted(ALLOWED_EXTENSIONS))}",
            "error",
        )
        return render_portal(400)

    resolved = resolve_safe_upload_path(safe_name)
    if resolved is None:
        flash("Invalid file path.", "error")
        return render_portal(400)

    final_name, target_path = resolved
    os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)
    uploaded_file.save(target_path)

    flash(f"File '{final_name}' uploaded successfully.", "success")
    return redirect(url_for("upload"))


@app.route("/download", methods=["GET"])
def download():
    if "file" not in request.args:
        return render_portal(200)

    requested_file = request.args.get("file", "").strip()
    if not requested_file:
        flash("Please specify a filename to download.", "error")
        return render_portal(400)

    resolved = resolve_safe_upload_path(requested_file)
    if resolved is None:
        flash("Invalid filename.", "error")
        return render_portal(400)

    safe_name, target_path = resolved
    if not os.path.isfile(target_path):
        flash(f"File '{safe_name}' not found.", "error")
        return render_portal(404)

    upload_root = os.path.realpath(app.config["UPLOAD_FOLDER"])
    return send_from_directory(upload_root, safe_name, as_attachment=True)


if __name__ == "__main__":
    app.run()
