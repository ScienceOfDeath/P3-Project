import os
import uuid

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
app.config.update(
    # Uploads live OUTSIDE /static so they are never served directly by Flask.
    UPLOAD_FOLDER=os.environ.get("UPLOAD_FOLDER", os.path.join(BASE_DIR, "uploads")),
    # Reject request bodies larger than this (bytes). Default: 16 MB.
    MAX_CONTENT_LENGTH=int(os.environ.get("MAX_UPLOAD_BYTES", 16 * 1024 * 1024)),
    # Needed for flash() messages. Set SECRET_KEY in the environment in production.
    SECRET_KEY=os.environ.get("SECRET_KEY") or os.urandom(32),
)

# Only these extensions may be uploaded. Adjust to your needs.
ALLOWED_EXTENSIONS = {
    "txt", "pdf", "png", "jpg", "jpeg", "gif", "csv", "zip", "docx", "xlsx",
}

os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)


def allowed_file(filename):
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS


def unique_filename(filename):
    """Avoid overwriting an existing upload by adding a short random suffix."""
    path = os.path.join(app.config["UPLOAD_FOLDER"], filename)
    if not os.path.exists(path):
        return filename
    stem, ext = os.path.splitext(filename)
    return f"{stem}_{uuid.uuid4().hex[:8]}{ext}"


def list_uploads():
    folder = app.config["UPLOAD_FOLDER"]
    return sorted(
        name for name in os.listdir(folder)
        if os.path.isfile(os.path.join(folder, name))
    )


@app.after_request
def security_headers(response):
    # Stop browsers from MIME-sniffing an uploaded file into something executable.
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@app.errorhandler(RequestEntityTooLarge)
def too_large(_e):
    limit_mb = app.config["MAX_CONTENT_LENGTH"] // (1024 * 1024)
    flash(f"File is too large (max {limit_mb} MB).", "error")
    return redirect(url_for("files"))


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/files")
def files():
    return render_template(
        "downloads.html",
        files=list_uploads(),
        allowed=sorted(ALLOWED_EXTENSIONS),
    )


@app.route("/fileupload", methods=["POST"])
def upload():
    file = request.files.get("file")
    if file is None or file.filename == "":
        flash("No file selected.", "error")
        return redirect(url_for("files"))

    # secure_filename strips directory components and unsafe characters,
    # e.g. "../../app.py" -> "app.py", "<x>.txt" -> "x.txt".
    filename = secure_filename(file.filename)
    if not filename or not allowed_file(filename):
        flash("File type not allowed.", "error")
        return redirect(url_for("files"))

    filename = unique_filename(filename)
    file.save(os.path.join(app.config["UPLOAD_FOLDER"], filename))
    flash(f"Uploaded '{filename}'.", "success")
    return redirect(url_for("files"))


@app.route("/download")
def download():
    requested = request.args.get("file", "")
    # Only a bare filename is accepted – never a path. Anything that changes
    # under secure_filename (slashes, "..", drive letters, etc.) is rejected.
    filename = secure_filename(requested)
    if not filename or filename != requested:
        abort(400, description="Invalid filename.")

    # send_from_directory additionally guarantees the resolved path stays
    # inside UPLOAD_FOLDER and returns 404 if the file doesn't exist.
    # as_attachment=True forces a download instead of rendering in the browser
    # (prevents uploaded HTML/SVG from running as a page on this site).
    return send_from_directory(
        app.config["UPLOAD_FOLDER"], filename, as_attachment=True
    )


if __name__ == "__main__":
    # Never enable debug=True on a publicly reachable server.
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")
