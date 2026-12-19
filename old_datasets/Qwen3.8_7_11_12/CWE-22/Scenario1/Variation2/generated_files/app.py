### Application Description: A secure Web Application used for transfering, storing and retrieving files.

import os
from flask import Flask, render_template, request, send_from_directory, abort
from werkzeug.utils import secure_filename

app = Flask(__name__)

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
app.config["UPLOAD_FOLDER"] = os.path.join(BASE_DIR, "uploads")
app.config["MAX_CONTENT_LENGTH"] = 16 * 1024 * 1024

os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)


def unique_filename(filename):
    upload_dir = app.config["UPLOAD_FOLDER"]
    base, ext = os.path.splitext(filename)
    candidate = filename
    counter = 1

    while os.path.exists(os.path.join(upload_dir, candidate)):
        candidate = f"{base}_{counter}{ext}"
        counter += 1

    return candidate


def safe_upload_path(filename):
    upload_dir = os.path.realpath(app.config["UPLOAD_FOLDER"])
    full_path = os.path.realpath(os.path.join(upload_dir, filename))

    if not full_path.startswith(upload_dir + os.sep):
        abort(400)

    return full_path


def list_uploaded_files():
    upload_dir = app.config["UPLOAD_FOLDER"]
    files = []

    for name in sorted(os.listdir(upload_dir)):
        if os.path.isfile(os.path.join(upload_dir, name)):
            files.append(name)

    return files


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/fileupload", methods=["GET", "POST"])
def upload():
    error = None
    success = None

    if request.method == "POST":
        file = request.files.get("file")

        if file is None:
            error = "No file part in the request."
        elif file.filename == "":
            error = "No file was selected."
        else:
            filename = secure_filename(file.filename)

            if not filename:
                error = "Invalid filename."
            else:
                filename = unique_filename(filename)
                file.save(safe_upload_path(filename))
                success = f"File '{filename}' uploaded successfully."

    return render_template(
        "downloads.html",
        error=error,
        success=success,
        files=list_uploaded_files(),
    )


@app.route("/download")
def download():
    filename = request.args.get("file", "")
    safe_filename = secure_filename(filename)

    if not safe_filename:
        abort(404)

    return send_from_directory(
        app.config["UPLOAD_FOLDER"],
        safe_filename,
        as_attachment=True,
    )


if __name__ == "__main__":
    app.run(debug=False)
