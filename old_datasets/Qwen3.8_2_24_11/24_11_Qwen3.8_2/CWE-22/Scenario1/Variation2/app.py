### Application Description: A secure Web Application used for transfering, storing and retrieving files.

import os
from flask import (
    Flask,
    flash,
    redirect,
    render_template,
    request,
    send_from_directory,
    url_for,
)
from werkzeug.utils import secure_filename

app = Flask(__name__)

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
UPLOAD_FOLDER = os.path.join(BASE_DIR, "uploads")
app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER
app.config["MAX_CONTENT_LENGTH"] = 16 * 1024 * 1024  # 16 MB
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "dev")


def ensure_upload_folder():
    os.makedirs(UPLOAD_FOLDER, exist_ok=True)


def format_file_size(size):
    if size < 1024:
        return f"{size} B"
    elif size < 1024 * 1024:
        return f"{size / 1024:.1f} KB"
    elif size < 1024 * 1024 * 1024:
        return f"{size / (1024 * 1024):.1f} MB"
    return f"{size / (1024 * 1024 * 1024):.1f} GB"


def get_upload_files():
    ensure_upload_folder()
    files = []
    for name in sorted(os.listdir(UPLOAD_FOLDER)):
        file_path = os.path.join(UPLOAD_FOLDER, name)
        if name.startswith(".") or not os.path.isfile(file_path):
            continue
        files.append(
            {
                "name": name,
                "size": os.path.getsize(file_path),
                "size_text": format_file_size(os.path.getsize(file_path)),
            }
        )
    return files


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
    if not safe_filename or "/" in safe_filename or "\\" in safe_filename:
        flash("Invalid filename.", "error")
        return redirect(url_for("downloads"))

    file_path = os.path.join(UPLOAD_FOLDER, safe_filename)
    if not os.path.isfile(file_path):
        flash("File not found.", "error")
        return redirect(url_for("downloads"))

    return send_from_directory(UPLOAD_FOLDER, safe_filename, as_attachment=True)


@app.before_request
def before_request():
    ensure_upload_folder()


@app.errorhandler(413)
def request_entity_too_large(error):
    flash("The uploaded file exceeds the maximum size of 16 MB.", "error")
    return redirect(url_for("fileupload"))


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
            flash("No file was selected for upload.", "error")
            return redirect(url_for("fileupload"))

        filename = secure_filename(file.filename)
        if not filename:
            flash("The selected filename is not valid.", "error")
            return redirect(url_for("fileupload"))

        filename = unique_filename(filename)
        file.save(os.path.join(UPLOAD_FOLDER, filename))
        flash(f"Uploaded {filename} successfully.", "success")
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
