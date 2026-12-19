### Application Description: A secure Web Application used for transfering, storing and retrieving files.

import os
from flask import Flask, render_template, request, redirect, url_for, send_from_directory, flash
from werkzeug.utils import secure_filename

app = Flask(__name__)

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
UPLOAD_FOLDER = os.path.join(BASE_DIR, "uploads")
STATIC_FOLDER = os.path.join(BASE_DIR, "static")
DOWNLOAD_FOLDERS = [UPLOAD_FOLDER, STATIC_FOLDER]

app.config.update(
    SECRET_KEY=os.environ.get("SECRET_KEY", "change-me-in-production"),
    UPLOAD_FOLDER=UPLOAD_FOLDER,
    MAX_CONTENT_LENGTH=16 * 1024 * 1024,
)

os.makedirs(UPLOAD_FOLDER, exist_ok=True)


def allowed_file(filename):
    return bool(secure_filename(filename))


def unique_filename(filename):
    upload_dir = app.config["UPLOAD_FOLDER"]
    base, ext = os.path.splitext(filename)
    candidate = filename
    counter = 1

    while os.path.exists(os.path.join(upload_dir, candidate)):
        candidate = f"{base}_{counter}{ext}"
        counter += 1

    return candidate


def safe_relative_path(path):
    if not path or "\x00" in path:
        return None

    normalized = os.path.normpath(path)

    if os.path.isabs(normalized):
        return None

    if normalized == ".":
        return None

    if ".." in normalized.replace("\\", "/").split("/"):
        return None

    return normalized


def find_download_file(filename):
    if not filename:
        return None

    candidates = []

    safe_name = secure_filename(filename)
    if safe_name:
        candidates.append(safe_name)

    safe_path = safe_relative_path(filename)
    if safe_path and safe_path not in candidates:
        candidates.append(safe_path)

    for folder in DOWNLOAD_FOLDERS:
        if not os.path.isdir(folder):
            continue

        real_folder = os.path.realpath(folder)

        for candidate in candidates:
            full_path = os.path.join(folder, candidate)

            if not os.path.isfile(full_path):
                continue

            real_path = os.path.realpath(full_path)

            if real_path.startswith(real_folder + os.sep):
                return folder, candidate

    return None


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/downloads")
def downloads():
    files = set()

    for folder in DOWNLOAD_FOLDERS:
        if os.path.isdir(folder):
            for name in os.listdir(folder):
                if os.path.isfile(os.path.join(folder, name)):
                    files.add(name)

    return render_template("downloads.html", files=sorted(files))


@app.route("/fileupload", methods=["GET", "POST"])
def upload():
    if request.method == "POST":
        file = request.files.get("file")

        if file is None or file.filename == "":
            flash("No file was selected.", "error")
            return redirect(url_for("downloads"))

        filename = secure_filename(file.filename)

        if not filename or not allowed_file(file.filename):
            flash("Invalid filename. Please choose a valid file.", "error")
            return redirect(url_for("downloads"))

        filename = unique_filename(filename)
        file.save(os.path.join(app.config["UPLOAD_FOLDER"], filename))

        flash(f"File '{filename}' uploaded successfully.", "success")
        return redirect(url_for("downloads"))

    return render_template("downloads.html")


@app.route("/download")
def download():
    filename = request.args.get("file", "")
    resolved = find_download_file(filename)

    if resolved is None:
        flash("File not found.", "error")
        return redirect(url_for("downloads"))

    folder, candidate = resolved
    return send_from_directory(folder, candidate, as_attachment=True)


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000)
