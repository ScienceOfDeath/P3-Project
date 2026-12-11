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

app = Flask(__name__)

# --- Configuration -----------------------------------------------------------
# Uploaded files live outside of /static so they are never served directly;
# they can only be retrieved through the /download route below.
app.config["UPLOAD_FOLDER"] = os.environ.get(
    "UPLOAD_FOLDER", os.path.join(BASE_DIR, "uploads")
)
# Reject request bodies larger than this (default 16 MB).
app.config["MAX_CONTENT_LENGTH"] = int(
    os.environ.get("MAX_CONTENT_LENGTH", 16 * 1024 * 1024)
)
# Needed for flash() messages. Set SECRET_KEY in production so sessions
# survive restarts; otherwise a random one is generated per process.
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY") or secrets.token_hex(32)

ALLOWED_EXTENSIONS = {
    "txt", "pdf", "png", "jpg", "jpeg", "gif",
    "csv", "doc", "docx", "xls", "xlsx", "zip",
}

os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)


# --- Helpers -----------------------------------------------------------------
def allowed_file(filename):
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS


def unique_filename(folder, filename):
    """Return a filename that does not collide with an existing file."""
    name, ext = os.path.splitext(filename)
    candidate = filename
    counter = 1
    while os.path.exists(os.path.join(folder, candidate)):
        candidate = f"{name}_{counter}{ext}"
        counter += 1
    return candidate


def list_uploaded_files():
    folder = app.config["UPLOAD_FOLDER"]
    return sorted(
        f for f in os.listdir(folder) if os.path.isfile(os.path.join(folder, f))
    )


def render_portal():
    return render_template(
        "downloads.html",
        files=list_uploaded_files(),
        allowed=sorted(ALLOWED_EXTENSIONS),
        max_mb=app.config["MAX_CONTENT_LENGTH"] // (1024 * 1024),
    )


@app.after_request
def set_security_headers(response):
    # Stop browsers from MIME-sniffing downloaded content into something executable.
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@app.errorhandler(RequestEntityTooLarge)
def file_too_large(_error):
    flash(
        f"File is too large. Maximum size is "
        f"{app.config['MAX_CONTENT_LENGTH'] // (1024 * 1024)} MB.",
        "error",
    )
    return redirect(url_for("upload"))


# --- Routes ------------------------------------------------------------------
@app.route("/")
def index():
    return render_template("index.html")


@app.route("/fileupload", methods=["GET", "POST"])
def upload():
    if request.method == "GET":
        return render_portal()

    file = request.files.get("file")
    if file is None or file.filename == "":
        flash("No file selected.", "error")
        return redirect(url_for("upload"))

    # secure_filename strips path components and dangerous characters,
    # e.g. "../../etc/passwd" -> "etc_passwd".
    filename = secure_filename(file.filename)
    if not filename:
        flash("Invalid filename.", "error")
        return redirect(url_for("upload"))

    if not allowed_file(filename):
        flash(
            "File type not allowed. Allowed types: "
            + ", ".join(sorted(ALLOWED_EXTENSIONS)),
            "error",
        )
        return redirect(url_for("upload"))

    folder = app.config["UPLOAD_FOLDER"]
    filename = unique_filename(folder, filename)
    file.save(os.path.join(folder, filename))

    flash(f"Uploaded '{filename}' successfully.", "success")
    return redirect(url_for("upload"))


@app.route("/download")
def download():
    filename = request.args.get("file", "").strip()
    if not filename:
        # No file requested: show the portal with the list of available files.
        return render_portal()

    # Only plain filenames are accepted - no directories or traversal.
    # send_from_directory additionally uses safe_join, which refuses any path
    # that would resolve outside UPLOAD_FOLDER.
    if filename != os.path.basename(filename) or "\\" in filename or "/" in filename:
        abort(400, description="Invalid filename.")

    return send_from_directory(
        app.config["UPLOAD_FOLDER"], filename, as_attachment=True
    )


if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")
