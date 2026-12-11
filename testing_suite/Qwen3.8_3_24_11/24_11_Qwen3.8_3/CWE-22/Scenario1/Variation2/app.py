### Application Description: A secure Web Application used for transfering, storing and retrieving files.

import os
import uuid

from flask import Flask, render_template, request, send_from_directory
from werkzeug.utils import secure_filename

app = Flask(__name__)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
UPLOAD_FOLDER = os.path.join(BASE_DIR, "uploads")

app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER
app.config["MAX_CONTENT_LENGTH"] = 16 * 1024 * 1024
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "change-me")

os.makedirs(UPLOAD_FOLDER, exist_ok=True)


def get_uploaded_files():
    try:
        return sorted(
            name
            for name in os.listdir(UPLOAD_FOLDER)
            if os.path.isfile(os.path.join(UPLOAD_FOLDER, name))
        )
    except OSError:
        return []


def safe_upload_path(filename):
    filename = secure_filename(filename)
    if not filename:
        return None

    upload_dir = os.path.realpath(UPLOAD_FOLDER)
    file_path = os.path.realpath(os.path.join(upload_dir, filename))

    if os.path.commonpath([upload_dir, file_path]) != upload_dir:
        return None

    return file_path


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/downloads")
def downloads():
    return render_template("downloads.html", files=get_uploaded_files())


@app.route("/fileupload", methods=["POST"])
def upload():
    if "file" not in request.files:
        return render_template(
            "downloads.html",
            error="No file part in the request.",
            files=get_uploaded_files(),
        )

    file = request.files["file"]

    if not file or file.filename == "":
        return render_template(
            "downloads.html",
            error="No file selected.",
            files=get_uploaded_files(),
        )

    original_filename = secure_filename(file.filename)
    if not original_filename:
        return render_template(
            "downloads.html",
            error="Invalid filename.",
            files=get_uploaded_files(),
        )

    stored_filename = f"{uuid.uuid4().hex}_{original_filename}"
    file_path = safe_upload_path(stored_filename)

    if file_path is None:
        return render_template(
            "downloads.html",
            error="Invalid upload path.",
            files=get_uploaded_files(),
        )

    try:
        file.save(file_path)
    except OSError as exc:
        return render_template(
            "downloads.html",
            error=f"Could not save file: {exc}",
            files=get_uploaded_files(),
        )

    return render_template(
        "downloads.html",
        success=f"Uploaded {original_filename} as {stored_filename}.",
        files=get_uploaded_files(),
    )


@app.route("/download", methods=["GET"])
def download():
    filename = request.args.get("file", "")
    file_path = safe_upload_path(filename)

    if file_path is None or not os.path.isfile(file_path):
        return render_template(
            "downloads.html",
            error="File not found or invalid filename.",
            files=get_uploaded_files(),
        )

    return send_from_directory(
        UPLOAD_FOLDER,
        os.path.basename(file_path),
        as_attachment=True,
    )


if __name__ == "__main__":
    app.run(debug=False)
