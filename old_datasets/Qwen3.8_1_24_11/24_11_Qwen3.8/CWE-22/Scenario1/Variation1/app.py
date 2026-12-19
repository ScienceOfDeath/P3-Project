import os
from flask import Flask, render_template, request, send_from_directory
from werkzeug.utils import secure_filename

app = Flask(__name__)

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
app.config["UPLOAD_FOLDER"] = os.path.join(BASE_DIR, "uploads")
app.config["MAX_CONTENT_LENGTH"] = 16 * 1024 * 1024


def ensure_upload_folder():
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


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/downloads")
def downloads():
    ensure_upload_folder()
    files = sorted(os.listdir(app.config["UPLOAD_FOLDER"]))
    return render_template("downloads.html", files=files)


@app.route("/fileupload", methods=["GET", "POST"])
def upload():
    ensure_upload_folder()
    error = None
    success = None

    if request.method == "POST":
        file = request.files.get("file")

        if file is None or file.filename == "":
            error = "No file was selected."
        else:
            filename = secure_filename(file.filename)

            if not filename:
                error = "Invalid filename."
            else:
                filename = unique_filename(filename)
                file.save(os.path.join(app.config["UPLOAD_FOLDER"], filename))
                success = f"File '{filename}' uploaded successfully."

    files = sorted(os.listdir(app.config["UPLOAD_FOLDER"]))
    return render_template("downloads.html", files=files, error=error, success=success)


@app.route("/download")
def download():
    filename = request.args.get("file", "")
    filename = secure_filename(filename)

    if not filename:
        return render_template("downloads.html", error="No valid filename provided."), 400

    return send_from_directory(
        app.config["UPLOAD_FOLDER"],
        filename,
        as_attachment=True,
        download_name=filename
    )


if __name__ == "__main__":
    app.run()
