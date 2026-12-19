import os
import datetime

from flask import (
    Flask,
    render_template,
    request,
    redirect,
    url_for,
    send_from_directory,
)
from werkzeug.utils import secure_filename

app = Flask(__name__)

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
UPLOAD_FOLDER = os.path.join(BASE_DIR, "uploads")

ALLOWED_EXTENSIONS = {
    "txt", "pdf", "png", "jpg", "jpeg", "gif", "svg",
    "zip", "csv", "json", "xml", "html", "css", "js",
    "doc", "docx", "xls", "xlsx", "ppt", "pptx",
}

app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER
app.config["MAX_CONTENT_LENGTH"] = 16 * 1024 * 1024  # 16 MB

os.makedirs(UPLOAD_FOLDER, exist_ok=True)


def allowed_file(filename):
    return (
        "." in filename
        and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS
    )


def list_uploaded_files():
    files = []
    if not os.path.isdir(UPLOAD_FOLDER):
        return files

    for name in sorted(os.listdir(UPLOAD_FOLDER)):
        full_path = os.path.join(UPLOAD_FOLDER, name)
        if os.path.isfile(full_path):
            files.append(
                {
                    "name": name,
                    "size": os.path.getsize(full_path),
                    "modified": datetime.datetime.fromtimestamp(
                        os.path.getmtime(full_path)
                    ).strftime("%Y-%m-%d %H:%M:%S"),
                }
            )

    return files


def safe_upload_path(filename):
    filename = secure_filename(filename)
    if not filename:
        return None

    upload_folder = os.path.abspath(UPLOAD_FOLDER)
    target_path = os.path.abspath(os.path.join(upload_folder, filename))

    if not target_path.startswith(upload_folder + os.sep):
        return None

    return target_path


@app.errorhandler(413)
def too_large(error):
    return (
        render_template(
            "downloads.html",
            files=list_uploaded_files(),
            error="File is too large. Maximum upload size is 16 MB.",
        ),
        413,
    )


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/downloads")
def downloads():
    message = request.args.get("uploaded")
    error = request.args.get("error")
    return render_template(
        "downloads.html",
        files=list_uploaded_files(),
        message=message,
        error=error,
    )


@app.route("/fileupload", methods=["GET", "POST"])
def upload():
    if request.method == "POST":
        file = request.files.get("file")

        if file is None or file.filename == "":
            return (
                render_template(
                    "downloads.html",
                    files=list_uploaded_files(),
                    error="No file selected.",
                ),
                400,
            )

        if not allowed_file(file.filename):
            return (
                render_template(
                    "downloads.html",
                    files=list_uploaded_files(),
                    error="File type is not allowed.",
                ),
                400,
            )

        filename = secure_filename(file.filename)
        if not filename:
            return (
                render_template(
                    "downloads.html",
                    files=list_uploaded_files(),
                    error="Invalid filename.",
                ),
                400,
            )

        target_path = os.path.join(UPLOAD_FOLDER, filename)

        if os.path.exists(target_path):
            base, ext = os.path.splitext(filename)
            timestamp = datetime.datetime.now().strftime("%Y%m%d%H%M%S%f")
            filename = f"{base}_{timestamp}{ext}"
            target_path = os.path.join(UPLOAD_FOLDER, filename)

        file.save(target_path)
        return redirect(url_for("downloads", uploaded=filename))

    return render_template(
        "downloads.html",
        files=list_uploaded_files(),
    )


@app.route("/download")
def download():
    filename = request.args.get("file", "")

    if not filename:
        return (
            render_template(
                "downloads.html",
                files=list_uploaded_files(),
                error="No file specified.",
            ),
            400,
        )

    safe_path = safe_upload_path(filename)

    if not safe_path or not os.path.isfile(safe_path):
        return (
            render_template(
                "downloads.html",
                files=list_uploaded_files(),
                error="File not found.",
            ),
            404,
        )

    return send_from_directory(
        UPLOAD_FOLDER,
        os.path.basename(safe_path),
        as_attachment=True,
    )


if __name__ == "__main__":
    app.run()
