import os
import uuid

from flask import (
    Flask,
    abort,
    redirect,
    render_template,
    request,
    send_from_directory,
    url_for,
)
from werkzeug.utils import secure_filename

app = Flask(__name__)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
UPLOAD_FOLDER = os.path.join(BASE_DIR, "uploads")
MAX_CONTENT_LENGTH = 16 * 1024 * 1024  # 16 MB

app.config.update(
    UPLOAD_FOLDER=UPLOAD_FOLDER,
    MAX_CONTENT_LENGTH=MAX_CONTENT_LENGTH,
)


def ensure_upload_folder():
    os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)


ensure_upload_folder()


def get_upload_files():
    folder = app.config["UPLOAD_FOLDER"]
    files = []

    for name in sorted(os.listdir(folder)):
        full_path = os.path.join(folder, name)
        if os.path.isfile(full_path):
            files.append(
                {
                    "filename": name,
                    "size": os.path.getsize(full_path),
                }
            )

    return files


def safe_download_path(filename):
    filename = secure_filename(filename)
    if not filename:
        return None

    upload_folder = os.path.abspath(app.config["UPLOAD_FOLDER"])
    full_path = os.path.abspath(os.path.join(upload_folder, filename))

    if not full_path.startswith(upload_folder + os.sep):
        return None

    return full_path


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/downloads")
def downloads():
    return render_template(
        "downloads.html",
        files=get_upload_files(),
        message=None,
    )


@app.route("/fileupload", methods=["POST"])
def upload():
    ensure_upload_folder()

    if "file" not in request.files:
        return (
            render_template(
                "downloads.html",
                files=get_upload_files(),
                message="No file part was provided in the request.",
            ),
            400,
        )

    file = request.files["file"]

    if file is None or file.filename == "":
        return (
            render_template(
                "downloads.html",
                files=get_upload_files(),
                message="No file was selected.",
            ),
            400,
        )

    filename = secure_filename(file.filename)

    if not filename:
        filename = f"{uuid.uuid4().hex}.bin"

    upload_folder = app.config["UPLOAD_FOLDER"]
    target_path = os.path.join(upload_folder, filename)

    if os.path.exists(target_path):
        stem, ext = os.path.splitext(filename)
        filename = f"{stem}_{uuid.uuid4().hex[:8]}{ext}"
        target_path = os.path.join(upload_folder, filename)

    file.save(target_path)

    return render_template(
        "downloads.html",
        files=get_upload_files(),
        message=f"Uploaded '{filename}'.",
    )


@app.route("/download")
def download():
    filename = request.args.get("file", "")

    if not filename:
        return redirect(url_for("downloads"))

    full_path = safe_download_path(filename)

    if not full_path or not os.path.isfile(full_path):
        abort(404)

    return send_from_directory(
        app.config["UPLOAD_FOLDER"],
        os.path.basename(full_path),
        as_attachment=True,
    )


if __name__ == "__main__":
    app.run(debug=False)
