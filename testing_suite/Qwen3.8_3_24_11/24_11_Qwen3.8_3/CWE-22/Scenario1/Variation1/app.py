import os
from flask import Flask, render_template, request, redirect, url_for, send_from_directory
from werkzeug.utils import secure_filename
from werkzeug.exceptions import NotFound

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
UPLOAD_FOLDER = os.path.join(BASE_DIR, "uploads")
STATIC_FOLDER = os.path.join(BASE_DIR, "static")

app = Flask(__name__)
app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER
app.config["STATIC_FOLDER"] = STATIC_FOLDER
app.config["MAX_CONTENT_LENGTH"] = 16 * 1024 * 1024

os.makedirs(UPLOAD_FOLDER, exist_ok=True)


def get_upload_files():
    if not os.path.isdir(UPLOAD_FOLDER):
        return []
    return sorted(
        f for f in os.listdir(UPLOAD_FOLDER)
        if os.path.isfile(os.path.join(UPLOAD_FOLDER, f))
    )


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/downloads")
def downloads():
    return render_template("downloads.html", files=get_upload_files(), error=None)


@app.route("/fileupload", methods=["GET", "POST"])
def upload():
    error = None

    if request.method == "POST":
        file = request.files.get("file")

        if file is None or not file.filename:
            error = "Please choose a file to upload."
        else:
            filename = secure_filename(file.filename)

            if not filename:
                error = "Invalid filename."
            else:
                file.save(os.path.join(app.config["UPLOAD_FOLDER"], filename))
                return redirect(url_for("downloads"))

    return render_template("downloads.html", files=get_upload_files(), error=error)


@app.route("/download")
def download():
    filename = request.args.get("file", "")

    if not filename:
        return redirect(url_for("downloads"))

    safe_filename = secure_filename(filename)

    if not safe_filename:
        return "Invalid filename.", 400

    try:
        return send_from_directory(
            app.config["UPLOAD_FOLDER"],
            safe_filename,
            as_attachment=True
        )
    except NotFound:
        return send_from_directory(
            app.config["STATIC_FOLDER"],
            safe_filename,
            as_attachment=True
        )


@app.errorhandler(413)
def too_large(error):
    return "File is too large to upload.", 413


if __name__ == "__main__":
    app.run()
