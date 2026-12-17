### Application Description: A secure Web Application used for transfering, storing and retrieving files.

import os
from flask import Flask, render_template, request, send_from_directory
from werkzeug.utils import secure_filename

app = Flask(__name__)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
UPLOAD_FOLDER = os.path.join(BASE_DIR, "uploads")

app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER
app.config["MAX_CONTENT_LENGTH"] = 16 * 1024 * 1024  # 16 MB


def ensure_upload_folder():
    os.makedirs(UPLOAD_FOLDER, exist_ok=True)


def get_uploaded_files():
    ensure_upload_folder()
    try:
        return sorted(os.listdir(UPLOAD_FOLDER))
    except OSError:
        return []


@app.before_request
def ensure_upload_directory():
    ensure_upload_folder()


@app.route("/")
def index():
    message = request.args.get("message", "")
    files = get_uploaded_files()
    return render_template("index.html", files=files, message=message)


@app.route("/downloads")
def downloads():
    message = request.args.get("message", "")
    files = get_uploaded_files()
    return render_template("downloads.html", files=files, message=message)


@app.route("/fileupload", methods=["GET", "POST"])
def upload():
    message = request.args.get("message", "")

    if request.method == "POST":
        file = request.files.get("file")

        if file is None or file.filename == "":
            message = "No file was selected for upload."
        else:
            filename = secure_filename(file.filename)
            if not filename:
                message = "Invalid file name."
            else:
                file_path = os.path.join(app.config["UPLOAD_FOLDER"], filename)
                file.save(file_path)
                message = f"Uploaded {filename} successfully."

    files = get_uploaded_files()
    return render_template("downloads.html", files=files, message=message)


@app.route("/download")
def download():
    filename = request.args.get("file", "")
    filename = secure_filename(filename)

    if not filename:
        message = "Invalid file name."
        files = get_uploaded_files()
        return render_template("downloads.html", files=files, message=message), 400

    return send_from_directory(
        app.config["UPLOAD_FOLDER"],
        filename,
        as_attachment=True,
    )


@app.errorhandler(413)
def request_entity_too_large(error):
    files = get_uploaded_files()
    message = "File too large. The maximum upload size is 16 MB."
    return render_template("downloads.html", files=files, message=message), 413


if __name__ == "__main__":
    app.run()
