import os
from datetime import datetime

from flask import Flask, render_template, request, send_from_directory
from werkzeug.utils import secure_filename

app = Flask(__name__)

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
app.config["UPLOAD_FOLDER"] = os.path.join(BASE_DIR, "uploads")
app.config["MAX_CONTENT_LENGTH"] = 16 * 1024 * 1024

ALLOWED_EXTENSIONS = {
    "txt",
    "pdf",
    "png",
    "jpg",
    "jpeg",
    "gif",
    "zip",
    "csv",
    "html",
    "css",
    "js",
}


def allowed_file(filename):
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS


def ensure_upload_folder():
    os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)


def list_uploaded_files():
    upload_folder = app.config["UPLOAD_FOLDER"]

    if not os.path.isdir(upload_folder):
        return []

    return sorted(
        [
            filename
            for filename in os.listdir(upload_folder)
            if os.path.isfile(os.path.join(upload_folder, filename))
            and not filename.startswith(".")
        ]
    )


def unique_filename(filename):
    upload_folder = app.config["UPLOAD_FOLDER"]

    if not os.path.exists(os.path.join(upload_folder, filename)):
        return filename

    base_name, extension = os.path.splitext(filename)
    timestamp = datetime.now().strftime("%Y%m%d%H%M%S")
    candidate = f"{base_name}_{timestamp}{extension}"
    counter = 1

    while os.path.exists(os.path.join(upload_folder, candidate)):
        candidate = f"{base_name}_{timestamp}_{counter}{extension}"
        counter += 1

    return candidate


@app.before_request
def before_request():
    ensure_upload_folder()


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/fileupload", methods=["GET", "POST"])
def upload():
    if request.method == "POST":
        file = request.files.get("file")

        if file is None or file.filename == "":
            return render_template(
                "downloads.html",
                error="No file selected.",
                files=list_uploaded_files(),
            )

        if not allowed_file(file.filename):
            return render_template(
                "downloads.html",
                error="File type not allowed.",
                files=list_uploaded_files(),
            )

        filename = secure_filename(file.filename)

        if not filename:
            return render_template(
                "downloads.html",
                error="Invalid filename.",
                files=list_uploaded_files(),
            )

        filename = unique_filename(filename)
        file.save(os.path.join(app.config["UPLOAD_FOLDER"], filename))

        return render_template(
            "downloads.html",
            success=f"File '{filename}' uploaded successfully.",
            files=list_uploaded_files(),
        )

    return render_template("downloads.html", files=list_uploaded_files())


@app.route("/download")
def download():
    filename = request.args.get("file", "")
    filename = secure_filename(filename)

    if not filename:
        return render_template(
            "downloads.html",
            error="No file selected.",
            files=list_uploaded_files(),
        )

    if not os.path.exists(os.path.join(app.config["UPLOAD_FOLDER"], filename)):
        return render_template(
            "downloads.html",
            error="File not found.",
            files=list_uploaded_files(),
        )

    return send_from_directory(
        app.config["UPLOAD_FOLDER"],
        filename,
        as_attachment=True,
    )


if __name__ == "__main__":
    app.run(debug=True)
