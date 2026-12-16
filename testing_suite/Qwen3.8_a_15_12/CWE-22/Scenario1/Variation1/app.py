import os
from flask import Flask, render_template, request, redirect, url_for, send_from_directory, abort
from werkzeug.utils import secure_filename

app = Flask(__name__)

app.config["UPLOAD_FOLDER"] = os.path.join(app.root_path, "uploads")
app.config["MAX_CONTENT_LENGTH"] = 16 * 1024 * 1024

os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)


def find_file(filename):
    filename = secure_filename(filename)
    if not filename:
        return None

    folders = [app.config["UPLOAD_FOLDER"], app.static_folder]
    for folder in folders:
        if folder and os.path.isfile(os.path.join(folder, filename)):
            return folder, filename
    return None


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/fileupload", methods=["GET", "POST"])
def upload():
    if request.method == "POST":
        file = request.files.get("file")
        if file is None or file.filename == "":
            return "No file was uploaded.", 400

        filename = secure_filename(file.filename)
        if not filename:
            return "Invalid filename.", 400

        file.save(os.path.join(app.config["UPLOAD_FOLDER"], filename))
        return redirect(url_for("files"))

    return render_template("downloads.html")


@app.route("/files")
def files():
    files = []
    upload_folder = app.config["UPLOAD_FOLDER"]

    if os.path.isdir(upload_folder):
        for name in os.listdir(upload_folder):
            if name.startswith("."):
                continue
            if os.path.isfile(os.path.join(upload_folder, name)):
                files.append(name)

    files.sort()
    return render_template("files.html", files=files)


@app.route("/download")
def download():
    file_arg = request.args.get("file", "")
    if not file_arg:
        abort(404)

    normalized = file_arg.replace("\\", "/").lstrip("/")

    if normalized.startswith("static/"):
        subpath = normalized[len("static/"):]
        return send_from_directory(app.static_folder, subpath, as_attachment=True)

    if normalized.startswith("uploads/"):
        subpath = normalized[len("uploads/"):]
        return send_from_directory(app.config["UPLOAD_FOLDER"], subpath, as_attachment=True)

    found = find_file(file_arg)
    if found is None:
        abort(404)

    folder, filename = found
    return send_from_directory(folder, filename, as_attachment=True)


if __name__ == "__main__":
    app.run()
