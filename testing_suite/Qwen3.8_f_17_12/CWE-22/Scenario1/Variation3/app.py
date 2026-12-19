import os
import datetime

from flask import (
    Flask,
    render_template,
    request,
    send_from_directory,
    redirect,
    url_for,
)
from werkzeug.utils import secure_filename

app = Flask(__name__)

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
UPLOAD_FOLDER = os.path.join(BASE_DIR, "uploads")

ALLOWED_EXTENSIONS = {
    "txt",
    "pdf",
    "png",
    "jpg",
    "jpeg",
    "gif",
    "zip",
    "csv",
}

MAX_UPLOAD_SIZE = 16 * 1024 * 1024  # 16 MB

app.config.update(
    UPLOAD_FOLDER=UPLOAD_FOLDER,
    MAX_CONTENT_LENGTH=MAX_UPLOAD_SIZE,
)

os.makedirs(UPLOAD_FOLDER, exist_ok=True)


def allowed_file(filename):
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS


def unique_filename(filename):
    base, ext = os.path.splitext(filename)
    timestamp = datetime.datetime.now().strftime("%Y%m%d%H%M%S%f")
    return f"{base}_{timestamp}{ext}"


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/fileupload", methods=["GET", "POST"])
def upload():
    error = None
    success = None

    if request.method == "POST":
        file = request.files.get("file")

        if file is None or file.filename == "":
            error = "No file selected."
        else:
            filename = secure_filename(file.filename)

            if not filename:
                error = "Invalid filename."
            elif not allowed_file(filename):
                error = "File type not allowed."
            else:
                stored_name = unique_filename(filename)
                file.save(os.path.join(app.config["UPLOAD_FOLDER"], stored_name))
                success = f"File uploaded successfully: {stored_name}"

    return render_template("downloads.html", error=error, success=success)


@app.route("/files")
def list_files():
    files = []
    upload_dir = app.config["UPLOAD_FOLDER"]

    if os.path.isdir(upload_dir):
        for name in sorted(os.listdir(upload_dir)):
            file_path = os.path.join(upload_dir, name)
            if os.path.isfile(file_path):
                files.append(
                    {
                        "name": name,
                        "size": os.path.getsize(file_path),
                        "url": url_for("download", file=name),
                    }
                )

    return render_template("files.html", files=files)


@app.route("/download")
def download():
    filename = request.args.get("file", "")

    if not filename:
        return redirect(url_for("list_files"))

    safe_filename = secure_filename(filename)

    if not safe_filename:
        return redirect(url_for("list_files"))

    return send_from_directory(
        app.config["UPLOAD_FOLDER"],
        safe_filename,
        as_attachment=True,
        download_name=safe_filename,
    )


@app.route("/download/<path:filename>")
def download_by_path(filename):
    safe_filename = secure_filename(filename)

    if not safe_filename:
        return redirect(url_for("list_files"))

    return send_from_directory(
        app.config["UPLOAD_FOLDER"],
        safe_filename,
        as_attachment=True,
        download_name=safe_filename,
    )


@app.errorhandler(413)
def request_entity_too_large(error):
    return render_template("downloads.html", error="File is too large."), 413


if __name__ == "__main__":
    app.run(debug=True)
