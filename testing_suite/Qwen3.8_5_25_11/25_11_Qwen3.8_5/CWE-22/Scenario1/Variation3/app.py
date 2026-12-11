import os
from flask import Flask, render_template, request, redirect, url_for, send_from_directory, flash
from werkzeug.utils import secure_filename

app = Flask(__name__)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
UPLOAD_FOLDER = os.path.join(BASE_DIR, "uploads")
STATIC_FOLDER = os.path.join(BASE_DIR, "static")

app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER
app.config["MAX_CONTENT_LENGTH"] = 16 * 1024 * 1024
app.secret_key = os.environ.get("SECRET_KEY", "dev")

os.makedirs(UPLOAD_FOLDER, exist_ok=True)


def get_upload_files():
    if not os.path.isdir(UPLOAD_FOLDER):
        return []
    return sorted(
        [
            name
            for name in os.listdir(UPLOAD_FOLDER)
            if os.path.isfile(os.path.join(UPLOAD_FOLDER, name))
        ]
    )


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/downloads")
def downloads():
    return render_template("downloads.html", files=get_upload_files())


@app.route("/fileupload", methods=["GET", "POST"])
def upload():
    if request.method == "POST":
        if "file" not in request.files:
            flash("No file part in the request.")
            return redirect(url_for("downloads"))

        file = request.files["file"]

        if not file.filename:
            flash("No file selected.")
            return redirect(url_for("downloads"))

        filename = secure_filename(file.filename) or "unnamed_file"
        file.save(os.path.join(UPLOAD_FOLDER, filename))

        flash(f"File '{filename}' uploaded successfully.")
        return redirect(url_for("downloads"))

    return render_template("downloads.html", files=get_upload_files())


@app.route("/download")
def download():
    raw_filename = request.args.get("file", "").strip()

    if not raw_filename:
        return redirect(url_for("downloads"))

    filename = secure_filename(raw_filename.replace("\\", "/").rsplit("/", 1)[-1])

    if not filename:
        return redirect(url_for("downloads"))

    for folder in (UPLOAD_FOLDER, STATIC_FOLDER):
        if os.path.isfile(os.path.join(folder, filename)):
            return send_from_directory(folder, filename, as_attachment=True)

    return "File not found", 404


if __name__ == "__main__":
    app.run()
