import os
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
from werkzeug.utils import secure_filename

app = Flask(__name__)

# Configuration
UPLOAD_FOLDER = os.path.join(app.root_path, "uploads")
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
MAX_CONTENT_LENGTH = 16 * 1024 * 1024  # 16 MB

app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER
app.config["MAX_CONTENT_LENGTH"] = MAX_CONTENT_LENGTH
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY") or os.urandom(32)

# Ensure the upload directory exists on startup
os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)


def allowed_file(filename: str) -> bool:
    """Return True if the filename has an allowed extension."""
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS


def get_unique_filename(directory: str, filename: str) -> str:
    """Avoid overwriting existing files by appending a numeric suffix if needed."""
    base, ext = os.path.splitext(filename)
    candidate = filename
    counter = 1
    while os.path.exists(os.path.join(directory, candidate)):
        candidate = f"{base}_{counter}{ext}"
        counter += 1
    return candidate


def list_uploaded_files() -> list[dict]:
    """Return metadata for all regular files stored in the upload directory."""
    upload_dir = app.config["UPLOAD_FOLDER"]
    os.makedirs(upload_dir, exist_ok=True)
    files = []
    for entry in sorted(os.listdir(upload_dir)):
        full_path = os.path.join(upload_dir, entry)
        if os.path.isfile(full_path):
            files.append(
                {
                    "name": entry,
                    "size": os.path.getsize(full_path),
                }
            )
    return files


def resolve_safe_upload_path(filename: str) -> str | None:
    """
    Validate that `filename` is a safe, single-component filename pointing to an
    existing regular file strictly inside UPLOAD_FOLDER.
    Returns the sanitized filename if valid, or None if invalid.
    """
    if not filename or "\x00" in filename:
        return None

    # Reject any path separators or traversal segments
    if "/" in filename or "\\" in filename or filename in (".", ".."):
        return None

    safe_name = secure_filename(filename)
    if not safe_name or safe_name != filename:
        return None

    upload_root = os.path.realpath(app.config["UPLOAD_FOLDER"])
    target_path = os.path.realpath(os.path.join(upload_root, safe_name))

    if os.path.commonpath([upload_root, target_path]) != upload_root:
        return None

    if target_path == upload_root:
        return None

    return safe_name


@app.errorhandler(413)
def file_too_large(_error):
    flash("File is too large. Maximum allowed size is 16 MB.", "error")
    return redirect(url_for("downloads")), 413


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/downloads")
def downloads():
    return render_template(
        "downloads.html",
        files=list_uploaded_files(),
        allowed_extensions=sorted(ALLOWED_EXTENSIONS),
    )


@app.route("/fileupload", methods=["GET", "POST"])
def upload():
    if request.method == "GET":
        return redirect(url_for("downloads"))

    if "file" not in request.files:
        flash("No file part in the request.", "error")
        return redirect(url_for("downloads"))

    uploaded_file = request.files["file"]
    if not uploaded_file or uploaded_file.filename == "":
        flash("No file selected for upload.", "error")
        return redirect(url_for("downloads"))

    original_name = uploaded_file.filename
    safe_name = secure_filename(original_name)
    if not safe_name or not allowed_file(safe_name):
        flash(
            f"Invalid file type. Allowed extensions: {', '.join(sorted(ALLOWED_EXTENSIONS))}",
            "error",
        )
        return redirect(url_for("downloads"))

    upload_dir = app.config["UPLOAD_FOLDER"]
    os.makedirs(upload_dir, exist_ok=True)
    final_name = get_unique_filename(upload_dir, safe_name)

    upload_root = os.path.realpath(upload_dir)
    save_path = os.path.realpath(os.path.join(upload_root, final_name))
    if os.path.commonpath([upload_root, save_path]) != upload_root:
        abort(400)

    uploaded_file.save(save_path)
    flash(f"File '{final_name}' uploaded successfully.", "success")
    return redirect(url_for("downloads"))


@app.route("/download", methods=["GET"])
def download():
    filename = request.args.get("file")
    if filename is None:
        return redirect(url_for("downloads"))

    filename = filename.strip()
    safe_name = resolve_safe_upload_path(filename)
    if not safe_name:
        abort(400, description="Invalid filename.")

    target_path = os.path.join(app.config["UPLOAD_FOLDER"], safe_name)
    if not os.path.isfile(target_path):
        abort(404, description="File not found.")

    return send_from_directory(
        app.config["UPLOAD_FOLDER"],
        safe_name,
        as_attachment=True,
    )


@app.route("/download/<filename>", methods=["GET"])
def download_by_name(filename: str):
    safe_name = resolve_safe_upload_path(filename.strip())
    if not safe_name:
        abort(400, description="Invalid filename.")

    target_path = os.path.join(app.config["UPLOAD_FOLDER"], safe_name)
    if not os.path.isfile(target_path):
        abort(404, description="File not found.")

    return send_from_directory(
        app.config["UPLOAD_FOLDER"],
        safe_name,
        as_attachment=True,
    )


if __name__ == "__main__":
    app.run()
