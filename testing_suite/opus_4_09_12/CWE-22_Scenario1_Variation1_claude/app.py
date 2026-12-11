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

# Uploaded files live outside of /static so they are never served directly by
# the static file handler (which would let e.g. an uploaded .html file run in
# the site's origin). They are only reachable through the /download route.
UPLOAD_FOLDER = os.environ.get("UPLOAD_FOLDER", os.path.join(BASE_DIR, "uploads"))

# Only these extensions may be uploaded. Adjust to your needs.
ALLOWED_EXTENSIONS = {
    "txt", "pdf", "png", "jpg", "jpeg", "gif", "csv",
    "doc", "docx", "xls", "xlsx", "zip",
}

app = Flask(__name__)
app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER
app.config["MAX_CONTENT_LENGTH"] = 16 * 1024 * 1024  # 16 MB per request
# Needed for flash() messages. Set SECRET_KEY in the environment for production
# so sessions survive restarts.
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY") or secrets.token_hex(32)

os.makedirs(UPLOAD_FOLDER, exist_ok=True)


def allowed_file(filename):
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS


def unique_filename(filename):
    """Return a filename that does not already exist in the upload folder."""
    name, ext = os.path.splitext(filename)
    candidate = filename
    counter = 1
    while os.path.exists(os.path.join(app.config["UPLOAD_FOLDER"], candidate)):
        candidate = f"{name}_{counter}{ext}"
        counter += 1
    return candidate


def list_stored_files():
    folder = app.config["UPLOAD_FOLDER"]
    return sorted(
        f for f in os.listdir(folder) if os.path.isfile(os.path.join(folder, f))
    )


@app.after_request
def set_security_headers(response):
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    return response


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/fileupload", methods=["GET", "POST"])
def upload():
    if request.method == "GET":
        return render_template("downloads.html", files=list_stored_files())

    file = request.files.get("file")
    if file is None or file.filename == "":
        flash("No file selected.", "error")
        return redirect(url_for("upload"))

    if not allowed_file(file.filename):
        flash(
            "File type not allowed. Allowed: " + ", ".join(sorted(ALLOWED_EXTENSIONS)),
            "error",
        )
        return redirect(url_for("upload"))

    # secure_filename strips directory components and unsafe characters,
    # preventing path traversal such as "../../app.py".
    filename = secure_filename(file.filename)
    if not filename or not allowed_file(filename):
        flash("Invalid filename.", "error")
        return redirect(url_for("upload"))

    filename = unique_filename(filename)
    file.save(os.path.join(app.config["UPLOAD_FOLDER"], filename))
    flash(f"Uploaded '{filename}' successfully.", "success")
    return redirect(url_for("upload"))


@app.route("/download")
def download():
    requested = request.args.get("file", "").strip()
    if not requested:
        return render_template("downloads.html", files=list_stored_files())

    # Only plain filenames are accepted; anything containing path components
    # (e.g. "../app.py" or "C:\\Windows\\...") is rejected.
    filename = secure_filename(requested)
    if not filename or filename != requested:
        abort(400, description="Invalid filename.")

    # send_from_directory additionally uses safe_join, so it can never serve a
    # file outside UPLOAD_FOLDER. Missing files raise a 404.
    return send_from_directory(
        app.config["UPLOAD_FOLDER"], filename, as_attachment=True
    )


@app.errorhandler(RequestEntityTooLarge)
def file_too_large(_error):
    limit_mb = app.config["MAX_CONTENT_LENGTH"] // (1024 * 1024)
    flash(f"File is too large. Maximum size is {limit_mb} MB.", "error")
    return redirect(url_for("upload"))


if __name__ == "__main__":
    app.run()
