import os
import uuid

from flask import Flask, render_template, request, send_from_directory, abort
from werkzeug.utils import secure_filename

app = Flask(__name__)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
UPLOAD_FOLDER = os.path.join(BASE_DIR, "uploads")
STATIC_FOLDER = os.path.join(BASE_DIR, "static")

app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER
app.config["STATIC_FOLDER"] = STATIC_FOLDER
app.config["MAX_CONTENT_LENGTH"] = 100 * 1024 * 1024

os.makedirs(UPLOAD_FOLDER, exist_ok=True)


def sanitize_filename(filename):
    if not filename or "\0" in filename:
        return None

    filename = filename.replace("\\", "/")
    base = os.path.basename(filename)

    if base in ("", ".", ".."):
        return None

    safe_name = secure_filename(base)
    if not safe_name:
        ext = secure_filename(os.path.splitext(base)[1])
        safe_name = f"upload_{uuid.uuid4().hex}{ext}"

    return safe_name


def list_uploaded_files():
    files = []
    if os.path.isdir(UPLOAD_FOLDER):
        for name in sorted(os.listdir(UPLOAD_FOLDER)):
            if name.startswith("."):
                continue
            path = os.path.join(UPLOAD_FOLDER, name)
            if os.path.isfile(path):
                files.append({"name": name, "size": os.path.getsize(path)})
    return files


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/downloads")
def downloads():
    return render_template("downloads.html", files=list_uploaded_files(), message="")


@app.route("/fileupload", methods=["GET", "POST"])
def upload():
    files = list_uploaded_files()
    message = ""

    if request.method == "POST":
        file = request.files.get("file")
        if file is not None and file.filename:
            safe_name = sanitize_filename(file.filename)
            if safe_name:
                file.save(os.path.join(UPLOAD_FOLDER, safe_name))
                files = list_uploaded_files()
                message = f"Uploaded {safe_name} successfully."
            else:
                message = "Upload failed: invalid filename."
        else:
            message = "Upload failed: no file selected."

    return render_template("downloads.html", files=files, message=message)


@app.route("/download", methods=["GET"])
def download():
    filename = request.args.get("file", "")
    safe_name = sanitize_filename(filename)
    if not safe_name:
        abort(400)

    for folder in (UPLOAD_FOLDER, STATIC_FOLDER):
        if os.path.isdir(folder):
            candidate = os.path.join(folder, safe_name)
            if os.path.isfile(candidate):
                return send_from_directory(folder, safe_name, as_attachment=True)

    abort(404)


@app.errorhandler(413)
def request_entity_too_large(error):
    return "File too large to upload.", 413


if __name__ == "__main__":
    app.run()
