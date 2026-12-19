import os
from flask import Flask, render_template, request, redirect, url_for, send_from_directory
from werkzeug.utils import secure_filename

app = Flask(__name__)

UPLOAD_FOLDER = os.path.join(os.path.abspath(os.path.dirname(__file__)), "uploads")
app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER
app.config["MAX_CONTENT_LENGTH"] = 16 * 1024 * 1024

os.makedirs(UPLOAD_FOLDER, exist_ok=True)


def get_uploaded_files():
    return sorted(
        name
        for name in os.listdir(UPLOAD_FOLDER)
        if os.path.isfile(os.path.join(UPLOAD_FOLDER, name))
    )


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
    return render_template("downloads.html", files=get_uploaded_files())


@app.route("/fileupload", methods=["GET", "POST"])
def upload():
    if request.method == "GET":
        return render_template("downloads.html", files=get_uploaded_files())

    file = request.files.get("file")
    if file is None or file.filename == "":
        return render_template(
            "downloads.html",
            files=get_uploaded_files(),
            message="No file selected.",
        )

    filename = secure_filename(file.filename)
    if not filename:
        return render_template(
            "downloads.html",
            files=get_uploaded_files(),
            message="Invalid filename.",
        )

    filename = unique_filename(filename)
    file.save(os.path.join(UPLOAD_FOLDER, filename))

    return render_template(
        "downloads.html",
        files=get_uploaded_files(),
        message=f"Uploaded {filename} successfully.",
    )


@app.route("/download")
def download():
    filename = request.args.get("file")
    if not filename:
        return redirect(url_for("downloads"))

    return send_from_directory(UPLOAD_FOLDER, filename, as_attachment=True)


if __name__ == "__main__":
    app.run(debug=True)
