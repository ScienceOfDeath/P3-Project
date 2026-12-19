import os
from flask import Flask, render_template, request, redirect, url_for, send_from_directory, abort
from werkzeug.utils import secure_filename

app = Flask(__name__)

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
app.config["UPLOAD_FOLDER"] = os.path.join(BASE_DIR, "uploads")
app.config["MAX_CONTENT_LENGTH"] = 16 * 1024 * 1024  # 16 MB

os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)


def get_upload_files():
    upload_dir = app.config["UPLOAD_FOLDER"]
    files = []
    for name in os.listdir(upload_dir):
        full_path = os.path.join(upload_dir, name)
        if os.path.isfile(full_path) and name != ".gitkeep":
            files.append(name)
    return sorted(files)


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/downloads")
def downloads():
    success = request.args.get("success")
    error = request.args.get("error")
    files = get_upload_files()
    return render_template("downloads.html", files=files, success=success, error=error)


@app.route("/fileupload", methods=["GET", "POST"])
def upload():
    if request.method == "POST":
        file = request.files.get("file")

        if file is None or file.filename == "":
            return redirect(url_for("downloads", error="No file selected."))

        filename = secure_filename(file.filename)

        if not filename:
            return redirect(url_for("downloads", error="Invalid filename."))

        file.save(os.path.join(app.config["UPLOAD_FOLDER"], filename))
        return redirect(url_for("downloads", success=filename))

    return render_template("downloads.html", files=get_upload_files())


@app.route("/download")
def download():
    filename = request.args.get("file", "")
    filename = secure_filename(filename)

    if not filename:
        abort(404)

    return send_from_directory(
        app.config["UPLOAD_FOLDER"],
        filename,
        as_attachment=True
    )


if __name__ == "__main__":
    app.run()
