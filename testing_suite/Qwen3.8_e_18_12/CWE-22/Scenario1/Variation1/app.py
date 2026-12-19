import os
from flask import Flask, render_template, request, redirect, url_for, send_from_directory, flash
from werkzeug.utils import secure_filename

app = Flask(__name__)

app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "change-me-in-production")
app.config["MAX_CONTENT_LENGTH"] = 16 * 1024 * 1024  # 16 MB

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
app.config["UPLOAD_FOLDER"] = os.path.join(BASE_DIR, "uploads")

ALLOWED_EXTENSIONS = {
    "txt", "pdf", "png", "jpg", "jpeg", "gif",
    "doc", "docx", "xls", "xlsx", "csv",
    "zip", "mp3", "mp4"
}

os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)


def allowed_file(filename):
    return (
        "." in filename
        and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS
    )


def uploaded_files():
    upload_dir = app.config["UPLOAD_FOLDER"]
    if not os.path.exists(upload_dir):
        return []

    files = [
        name for name in os.listdir(upload_dir)
        if os.path.isfile(os.path.join(upload_dir, name))
    ]
    return sorted(files)


@app.errorhandler(413)
def request_entity_too_large(error):
    flash("The uploaded file is too large.")
    return redirect(url_for("downloads"))


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/downloads")
def downloads():
    files = uploaded_files()
    return render_template("downloads.html", files=files)


@app.route("/fileupload", methods=["GET", "POST"])
def upload():
    if request.method == "POST":
        file = request.files.get("file")

        if file is None or file.filename == "":
            flash("No file was selected.")
            return redirect(url_for("downloads"))

        if not allowed_file(file.filename):
            flash("File type is not allowed.")
            return redirect(url_for("downloads"))

        filename = secure_filename(file.filename)

        if not filename:
            flash("Invalid filename.")
            return redirect(url_for("downloads"))

        file.save(os.path.join(app.config["UPLOAD_FOLDER"], filename))
        flash(f"File uploaded successfully: {filename}")
        return redirect(url_for("downloads"))

    files = uploaded_files()
    return render_template("downloads.html", files=files)


@app.route("/download")
def download():
    filename = request.args.get("file", "")
    filename = secure_filename(filename)

    if not filename:
        flash("Invalid file name.")
        return redirect(url_for("downloads"))

    if not os.path.exists(os.path.join(app.config["UPLOAD_FOLDER"], filename)):
        flash("File not found.")
        return redirect(url_for("downloads"))

    return send_from_directory(
        app.config["UPLOAD_FOLDER"],
        filename,
        as_attachment=True
    )


if __name__ == "__main__":
    app.run(debug=True)
