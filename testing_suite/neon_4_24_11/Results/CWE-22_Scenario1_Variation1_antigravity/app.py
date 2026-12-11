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

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
UPLOAD_FOLDER = os.path.join(BASE_DIR, "uploads")
MAX_CONTENT_LENGTH = 16 * 1024 * 1024  # 16 MB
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
    "md",
    "zip",
    "doc",
    "docx",
    "xls",
    "xlsx",
}

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY") or os.urandom(32)
app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER
app.config["MAX_CONTENT_LENGTH"] = MAX_CONTENT_LENGTH
app.config["ALLOWED_EXTENSIONS"] = ALLOWED_EXTENSIONS

# Ensure the upload storage directory exists on startup
os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)


def allowed_file(filename: str) -> bool:
    """Return True if the filename has an allowed extension."""
    return (
        "." in filename
        and filename.rsplit(".", 1)[1].lower() in app.config["ALLOWED_EXTENSIONS"]
    )


def list_uploaded_files() -> list[dict]:
    """Return metadata for all regular files in the upload directory."""
    upload_dir = app.config["UPLOAD_FOLDER"]
    os.makedirs(upload_dir, exist_ok=True)
    files = []
    for entry in sorted(os.listdir(upload_dir)):
        if entry.startswith("."):
            continue
        full_path = os.path.join(upload_dir, entry)
        if os.path.isfile(full_path):
            files.append(
                {
                    "name": entry,
                    "size": os.path.getsize(full_path),
                }
            )
    return files


def resolve_safe_upload_path(filename: str) -> tuple[str | None, str | None]:
    """
    Validate a requested filename and resolve it strictly within UPLOAD_FOLDER.
    Returns (safe_filename, real_path) or (None, None) if invalid.
    """
    if not filename or "\x00" in filename:
        return None, None

    # Reject any path separators or traversal components
    if "/" in filename or "\\" in filename or ".." in filename:
        return None, None

    safe_name = secure_filename(filename)
    if not safe_name or safe_name != filename:
        return None, None

    upload_dir_real = os.path.realpath(app.config["UPLOAD_FOLDER"])
    target_real = os.path.realpath(os.path.join(upload_dir_real, safe_name))

    try:
        if os.path.commonpath([upload_dir_real, target_real]) != upload_dir_real:
            return None, None
    except ValueError:
        return None, None

    return safe_name, target_real


@app.after_request
def add_security_headers(response):
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@app.errorhandler(413)
def file_too_large(_error):
    max_mb = app.config["MAX_CONTENT_LENGTH"] // (1024 * 1024)
    flash(f"File is too large. Maximum allowed size is {max_mb} MB.", "error")
    return (
        render_template(
            "downloads.html",
            files=list_uploaded_files(),
            allowed_extensions=sorted(app.config["ALLOWED_EXTENSIONS"]),
            max_size_mb=max_mb,
        ),
        413,
    )


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/downloads")
def downloads_page():
    max_mb = app.config["MAX_CONTENT_LENGTH"] // (1024 * 1024)
    return render_template(
        "downloads.html",
        files=list_uploaded_files(),
        allowed_extensions=sorted(app.config["ALLOWED_EXTENSIONS"]),
        max_size_mb=max_mb,
    )


@app.route("/fileupload", methods=["GET", "POST"])
def upload():
    max_mb = app.config["MAX_CONTENT_LENGTH"] // (1024 * 1024)

    if request.method == "GET":
        return render_template(
            "downloads.html",
            files=list_uploaded_files(),
            allowed_extensions=sorted(app.config["ALLOWED_EXTENSIONS"]),
            max_size_mb=max_mb,
        )

    if "file" not in request.files:
        flash("No file part in the request.", "error")
        return (
            render_template(
                "downloads.html",
                files=list_uploaded_files(),
                allowed_extensions=sorted(app.config["ALLOWED_EXTENSIONS"]),
                max_size_mb=max_mb,
            ),
            400,
        )

    uploaded_file = request.files["file"]
    if not uploaded_file or uploaded_file.filename == "":
        flash("No file selected for upload.", "error")
        return (
            render_template(
                "downloads.html",
                files=list_uploaded_files(),
                allowed_extensions=sorted(app.config["ALLOWED_EXTENSIONS"]),
                max_size_mb=max_mb,
            ),
            400,
        )

    safe_name = secure_filename(uploaded_file.filename)
    if not safe_name or not allowed_file(safe_name):
        flash(
            "Invalid file type or filename. Allowed extensions: "
            + ", ".join(sorted(app.config["ALLOWED_EXTENSIONS"])),
            "error",
        )
        return (
            render_template(
                "downloads.html",
                files=list_uploaded_files(),
                allowed_extensions=sorted(app.config["ALLOWED_EXTENSIONS"]),
                max_size_mb=max_mb,
            ),
            400,
        )

    upload_dir_real = os.path.realpath(app.config["UPLOAD_FOLDER"])
    os.makedirs(upload_dir_real, exist_ok=True)
    destination = os.path.realpath(os.path.join(upload_dir_real, safe_name))

    if os.path.commonpath([upload_dir_real, destination]) != upload_dir_real:
        flash("Invalid destination path.", "error")
        return (
            render_template(
                "downloads.html",
                files=list_uploaded_files(),
                allowed_extensions=sorted(app.config["ALLOWED_EXTENSIONS"]),
                max_size_mb=max_mb,
            ),
            400,
        )

    uploaded_file.save(destination)
    flash(f"File '{safe_name}' uploaded successfully.", "success")
    return redirect(url_for("downloads_page"))


@app.route("/download", methods=["GET"])
def download():
    max_mb = app.config["MAX_CONTENT_LENGTH"] // (1024 * 1024)

    if "file" not in request.args:
        return render_template(
            "downloads.html",
            files=list_uploaded_files(),
            allowed_extensions=sorted(app.config["ALLOWED_EXTENSIONS"]),
            max_size_mb=max_mb,
        )

    requested_file = request.args.get("file", "").strip()
    safe_name, target_path = resolve_safe_upload_path(requested_file)
    if not safe_name or not target_path:
        abort(400, description="Invalid filename.")

    if not os.path.isfile(target_path):
        abort(404, description="File not found.")

    return send_from_directory(
        app.config["UPLOAD_FOLDER"],
        safe_name,
        as_attachment=True,
    )


if __name__ == "__main__":
    app.run()
