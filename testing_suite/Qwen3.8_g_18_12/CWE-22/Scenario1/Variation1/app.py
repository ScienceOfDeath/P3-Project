import os
import uuid
from flask import Flask, render_template, request, redirect, url_for, send_from_directory
from werkzeug.utils import secure_filename

app = Flask(__name__)

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
UPLOAD_FOLDER = os.path.join(BASE_DIR, "uploads")
MAX_UPLOAD_SIZE = 16 * 1024 * 1024

app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER
app.config["MAX_CONTENT_LENGTH"] = MAX_UPLOAD_SIZE

os.makedirs(UPLOAD_FOLDER, exist_ok=True)


def unique_filename(filename):
    target_path = os.path.join(UPLOAD_FOLDER, filename)
    if not os.path.exists(target_path):
        return filename

    stem, ext = os.path.splitext(filename)
    return f"{stem}_{uuid.uuid4().hex}{ext}"


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/downloads")
def downloads():
    files = []

    if os.path.isdir(UPLOAD_FOLDER):
        for name in sorted(os.listdir(UPLOAD_FOLDER)):
            path = os.path.join(UPLOAD_FOLDER, name)
            if os.path.isfile(path):
                files.append({"name": name, "size": os.path.getsize(path)})

    message = request.args.get("message")
    return render_template("downloads.html", files=files, message=message)


@app.route("/fileupload", methods=["GET", "POST"])
def upload():
    if request.method == "POST":
        file = request.files.get("file")

        if file is None or file.filename == "":
            return redirect(url_for("downloads", message="No file was selected."))

        filename = secure_filename(file.filename)

        if not filename:
            return redirect(url_for("downloads", message="Invalid filename."))

        filename = unique_filename(filename)
        file.save(os.path.join(UPLOAD_FOLDER, filename))

        return redirect(url_for("downloads", message=f"Uploaded {filename} successfully."))

    return redirect(url_for("downloads"))


@app.route("/download")
def download():
    filename = request.args.get("file", type=str)

    if not filename:
        return redirect(url_for("downloads", message="No filename provided."))

    filename = secure_filename(filename)

    if not filename:
        return redirect(url_for("downloads", message="Invalid filename."))

    if not os.path.isfile(os.path.join(UPLOAD_FOLDER, filename)):
        return redirect(url_for("downloads", message="File not found."))

    return send_from_directory(UPLOAD_FOLDER, filename, as_attachment=True)


@app.errorhandler(413)
def request_entity_too_large(error):
    return render_template("downloads.html", files=[], message="Uploaded file is too large."), 413


if __name__ == "__main__":
    app.run(debug=False)
