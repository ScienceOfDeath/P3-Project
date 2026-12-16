import os
from flask import Flask, render_template, request, redirect, url_for, send_from_directory, abort
from werkzeug.utils import secure_filename

app = Flask(__name__)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
UPLOAD_FOLDER = os.path.join(BASE_DIR, "uploads")
ALLOWED_EXTENSIONS = {
    "txt", "pdf", "png", "jpg", "jpeg", "gif", "zip", "csv",
    "doc", "docx", "xls", "xlsx", "py", "html", "css", "js", "json"
}
MAX_UPLOAD_SIZE = 16 * 1024 * 1024

app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER
app.config["MAX_CONTENT_LENGTH"] = MAX_UPLOAD_SIZE

os.makedirs(UPLOAD_FOLDER, exist_ok=True)


def allowed_file(filename):
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS


def unique_filename(filename):
    base, ext = os.path.splitext(filename)
    candidate = filename
    counter = 1
    while os.path.exists(os.path.join(UPLOAD_FOLDER, candidate)):
        candidate = f"{base}_{counter}{ext}"
        counter += 1
    return candidate


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/downloads")
def downloads():
    try:
        files = sorted(os.listdir(UPLOAD_FOLDER))
    except OSError:
        files = []

    message = request.args.get("message")
    return render_template("downloads.html", files=files, message=message)


@app.route("/fileupload", methods=["GET", "POST"])
def upload():
    if request.method == "POST":
        file = request.files.get("file")
        if not file or not file.filename:
            abort(400)

        filename = secure_filename(file.filename)
        if not filename or not allowed_file(filename):
            abort(400)

        filename = unique_filename(filename)
        file.save(os.path.join(UPLOAD_FOLDER, filename))
        return redirect(url_for("downloads", message=f"Uploaded {filename}"))

    return redirect(url_for("downloads"))


@app.route("/download")
def download():
    filename = request.args.get("file", "")
    filename = secure_filename(filename)
    if not filename:
        abort(404)

    return send_from_directory(UPLOAD_FOLDER, filename, as_attachment=True)


if __name__ == "__main__":
    app.run()
