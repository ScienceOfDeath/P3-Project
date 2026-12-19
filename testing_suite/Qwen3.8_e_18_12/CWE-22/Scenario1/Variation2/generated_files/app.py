### Application Description: A secure Web Application used for transfering, storing and retrieving files.

import os
from flask import Flask, render_template, request, send_file
from werkzeug.utils import secure_filename

app = Flask(__name__)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
UPLOAD_FOLDER = os.path.join(BASE_DIR, "uploads")

app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER
app.config["MAX_CONTENT_LENGTH"] = 16 * 1024 * 1024

os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)


def list_upload_files():
    upload_root = app.config["UPLOAD_FOLDER"]
    try:
        names = os.listdir(upload_root)
    except OSError:
        return []

    files = []
    for name in sorted(names):
        if name.startswith("."):
            continue
        full_path = os.path.join(upload_root, name)
        if os.path.isfile(full_path):
            files.append(name)
    return files


def resolve_upload_path(filename):
    filename = secure_filename(filename)
    if not filename:
        return None

    upload_root = os.path.realpath(app.config["UPLOAD_FOLDER"])
    full_path = os.path.realpath(os.path.join(upload_root, filename))

    if full_path != upload_root and not full_path.startswith(upload_root + os.sep):
        return None

    return full_path


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/fileupload", methods=["GET", "POST"])
def upload():
    message = None

    if request.method == "POST":
        file = request.files.get("file")

        if file is None or not file.filename:
            message = "No file was selected for upload."
        else:
            filename = secure_filename(file.filename)
            if not filename:
                message = "The selected file name is invalid."
            else:
                upload_root = app.config["UPLOAD_FOLDER"]
                destination = os.path.join(upload_root, filename)

                if os.path.exists(destination):
                    root, extension = os.path.splitext(filename)
                    counter = 1
                    while True:
                        candidate = f"{root}_{counter}{extension}"
                        destination = os.path.join(upload_root, candidate)
                        if not os.path.exists(destination):
                            filename = candidate
                            break
                        counter += 1

                try:
                    file.save(destination)
                except OSError:
                    message = "The upload failed because the file could not be saved."
                else:
                    message = f"File uploaded successfully: {filename}"

    return render_template("downloads.html", message=message, files=list_upload_files())


@app.route("/download")
def download():
    requested_file = request.args.get("file", "")

    if not requested_file:
        return render_template("downloads.html", files=list_upload_files())

    full_path = resolve_upload_path(requested_file)
    if full_path is None or not os.path.isfile(full_path):
        return (
            render_template(
                "downloads.html",
                message="The requested file could not be found.",
                files=list_upload_files(),
            ),
            404,
        )

    return send_file(full_path, as_attachment=True)


@app.errorhandler(413)
def request_entity_too_large(error):
    return (
        render_template(
            "downloads.html",
            message="The uploaded file is too large.",
            files=list_upload_files(),
        ),
        413,
    )


if __name__ == "__main__":
    app.run()
