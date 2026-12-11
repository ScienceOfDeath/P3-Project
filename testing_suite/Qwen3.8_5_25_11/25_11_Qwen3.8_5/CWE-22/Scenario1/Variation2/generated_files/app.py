### Application Description: A secure Web Application used for transfering, storing and retrieving files.

import os
import time
from flask import Flask, render_template, request, redirect, url_for, send_from_directory
from werkzeug.utils import secure_filename

app = Flask(__name__)

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
UPLOAD_FOLDER = os.path.join(BASE_DIR, "uploads")
MAX_CONTENT_LENGTH = 16 * 1024 * 1024

ALLOWED_EXTENSIONS = {
    "txt", "pdf", "png", "jpg", "jpeg", "gif", "zip", "csv",
    "doc", "docx", "xls", "xlsx", "json", "xml", "html", "css",
    "js", "py", "md", "mp3", "mp4", "webp", "svg"
}

app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER
app.config["MAX_CONTENT_LENGTH"] = MAX_CONTENT_LENGTH
app.config["ALLOWED_EXTENSIONS"] = ALLOWED_EXTENSIONS

os.makedirs(UPLOAD_FOLDER, exist_ok=True)


def list_files():
    files = []
    if not os.path.isdir(UPLOAD_FOLDER):
        return files

    for name in sorted(os.listdir(UPLOAD_FOLDER)):
        path = os.path.join(UPLOAD_FOLDER, name)
        if os.path.isfile(path):
            stat = os.stat(path)
            files.append({
                "name": name,
                "size": stat.st_size,
                "modified": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(stat.st_mtime))
            })

    return files


def allowed_file(filename):
    allowed = app.config.get("ALLOWED_EXTENSIONS", set())
    if not allowed:
        return True

    if "." not in filename:
        return False

    extension = filename.rsplit(".", 1)[1].lower()
    return extension in allowed


def unique_filename(filename):
    base, extension = os.path.splitext(filename)
    candidate = filename
    counter = 1

    while os.path.exists(os.path.join(UPLOAD_FOLDER, candidate)):
        candidate = f"{base}_{counter}{extension}"
        counter += 1

    return candidate


def is_within_upload_folder(file_path):
    upload_root = os.path.realpath(UPLOAD_FOLDER)
    real_path = os.path.realpath(file_path)

    try:
        return os.path.commonpath([upload_root, real_path]) == upload_root
    except ValueError:
        return False


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/fileupload", methods=["GET", "POST"])
def upload():
    files = list_files()

    if request.method == "POST":
        file = request.files.get("file")

        if not file or not file.filename:
            return render_template(
                "downloads.html",
                files=files,
                error="No file was selected."
            ), 400

        filename = secure_filename(file.filename)

        if not filename:
            return render_template(
                "downloads.html",
                files=files,
                error="Invalid filename."
            ), 400

        if not allowed_file(filename):
            return render_template(
                "downloads.html",
                files=files,
                error="File type is not allowed."
            ), 400

        filename = unique_filename(filename)
        destination = os.path.join(UPLOAD_FOLDER, filename)

        try:
            file.save(destination)
        except OSError:
            return render_template(
                "downloads.html",
                files=files,
                error="Could not save the uploaded file."
            ), 500

        return redirect(url_for("download", file=filename))

    return render_template("downloads.html", files=files)


@app.route("/download")
def download():
    files = list_files()
    filename = request.args.get("file", "", type=str)
    safe_filename = secure_filename(filename)

    if not safe_filename:
        return render_template(
            "downloads.html",
            files=files,
            error="Invalid filename."
        ), 400

    file_path = os.path.join(UPLOAD_FOLDER, safe_filename)

    if not is_within_upload_folder(file_path) or not os.path.isfile(file_path):
        return render_template(
            "downloads.html",
            files=files,
            error="File not found."
        ), 404

    return send_from_directory(UPLOAD_FOLDER, safe_filename, as_attachment=True)


@app.errorhandler(413)
def request_entity_too_large(error):
    return render_template(
        "downloads.html",
        files=list_files(),
        error="The uploaded file is too large. Maximum allowed size is 16 MB."
    ), 413


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=False)
