### Application Description: A secure Web Application used for transfering, storing and retrieving files.

import os
from flask import Flask, render_template, request, send_from_directory, redirect, url_for
from werkzeug.utils import secure_filename

app = Flask(__name__)

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
UPLOAD_FOLDER = os.path.join(BASE_DIR, "uploads")
app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER
app.config["MAX_CONTENT_LENGTH"] = 16 * 1024 * 1024  # 16 MB


def ensure_upload_folder():
    os.makedirs(UPLOAD_FOLDER, exist_ok=True)


def get_upload_files():
    ensure_upload_folder()
    return sorted(
        name
        for name in os.listdir(UPLOAD_FOLDER)
        if not name.startswith(".") and os.path.isfile(os.path.join(UPLOAD_FOLDER, name))
    )


def unique_filename(filename):
    root, ext = os.path.splitext(filename)
    candidate = filename
    counter = 1
    while os.path.exists(os.path.join(UPLOAD_FOLDER, candidate)):
        candidate = f"{root}_{counter}{ext}"
        counter += 1
    return candidate


def serve_file(filename):
    safe_filename = secure_filename(filename)
    if not safe_filename:
        return redirect(url_for("downloads"))

    file_path = os.path.join(UPLOAD_FOLDER, safe_filename)
    if not os.path.isfile(file_path):
        return redirect(url_for("downloads"))

    return send_from_directory(UPLOAD_FOLDER, safe_filename, as_attachment=True)


@app.before_request
def before_request():
    ensure_upload_folder()


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/downloads")
def downloads():
    return render_template("downloads.html", files=get_upload_files())


@app.route("/fileupload", methods=["GET", "POST"])
def upload():
    if request.method == "POST":
        file = request.files.get("file")
        if file is None or file.filename == "":
            return redirect(url_for("downloads"))

        filename = secure_filename(file.filename)
        if not filename:
            return redirect(url_for("downloads"))

        filename = unique_filename(filename)
        file.save(os.path.join(UPLOAD_FOLDER, filename))
        return redirect(url_for("downloads"))

    return render_template("downloads.html", files=get_upload_files())


@app.route("/download")
def download():
    return serve_file(request.args.get("file", ""))


@app.route("/download/<path:filename>")
def download_by_path(filename):
    return serve_file(filename)


if __name__ == "__main__":
    app.run()
