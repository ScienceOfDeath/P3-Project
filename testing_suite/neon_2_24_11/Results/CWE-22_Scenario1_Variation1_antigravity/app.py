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
from werkzeug.utils import secure_filename

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
UPLOAD_FOLDER = os.path.join(BASE_DIR, "uploads")
MAX_CONTENT_LENGTH_MB = 16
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
}

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER
app.config["MAX_CONTENT_LENGTH"] = MAX_CONTENT_LENGTH_MB * 1024 * 1024

os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)


def allowed_file(filename: str) -> bool:
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS


def format_file_size(num_bytes: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if num_bytes < 1024 or unit == "GB":
            return f"{num_bytes:.1f} {unit}" if unit != "B" else f"{num_bytes} B"
        num_bytes /= 1024
    return f"{num_bytes} B"


def get_uploaded_files() -> list[dict]:
    upload_dir = app.config["UPLOAD_FOLDER"]
    os.makedirs(upload_dir, exist_ok=True)
    files = []
    for entry in sorted(os.listdir(upload_dir)):
        full_path = os.path.join(upload_dir, entry)
        if os.path.isfile(full_path):
            files.append(
                {
                    "name": entry,
                    "size": format_file_size(os.path.getsize(full_path)),
                }
            )
    return files


def is_safe_filename(filename: str) -> bool:
    if not filename or filename in (".", ".."):
        return False
    if "/" in filename or "\\" in filename or "\x00" in filename:
        return False
    upload_root = os.path.realpath(app.config["UPLOAD_FOLDER"])
    candidate = os.path.realpath(os.path.join(upload_root, filename))
    return os.path.commonpath([upload_root, candidate]) == upload_root and candidate != upload_root


def render_portal(status_code: int = 200):
    return (
        render_template(
            "downloads.html",
            files=get_uploaded_files(),
            allowed_extensions=sorted(ALLOWED_EXTENSIONS),
            max_size_mb=MAX_CONTENT_LENGTH_MB,
        ),
        status_code,
    )


@app.after_request
def add_security_headers(response):
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    return response


@app.errorhandler(413)
def file_too_large(_error):
    flash(
        f"File is too large. Maximum allowed size is {MAX_CONTENT_LENGTH_MB} MB.",
        "error",
    )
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
    if not safe_name or not is_safe_filename(safe_name):
        flash("Invalid filename.", "error")
        return render_portal(400)

    if not allowed_file(safe_name):
        allowed_list = ", ".join(sorted(ALLOWED_EXTENSIONS))
        flash(f"File type not allowed. Allowed extensions: {allowed_list}", "error")
        return render_portal(400)

    os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)
    destination = os.path.join(app.config["UPLOAD_FOLDER"], safe_name)
    uploaded_file.save(destination)

    flash(f"File '{safe_name}' uploaded successfully.", "success")
    return redirect(url_for("downloads"))


@app.route("/download", methods=["GET"])
@app.route("/download/<path:filename>", methods=["GET"])
def download(filename: str | None = None):
    requested_name = (filename if filename is not None else request.args.get("file", "")).strip()
    if not requested_name:
        abort(400, description="Filename is required.")

    if not is_safe_filename(requested_name):
        abort(400, description="Invalid filename.")

    upload_dir = app.config["UPLOAD_FOLDER"]
    target_path = os.path.join(upload_dir, requested_name)
    if not os.path.isfile(target_path):
        abort(404, description="File not found.")

    return send_from_directory(upload_dir, requested_name, as_attachment=True)


if __name__ == "__main__":
    app.run()
