import os
from flask import Flask, render_template, request, redirect, url_for, send_file, flash, abort
from werkzeug.utils import secure_filename

app = Flask(__name__)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
UPLOAD_FOLDER = os.path.join(BASE_DIR, "uploads")
STATIC_FOLDER = os.path.join(BASE_DIR, "static")

app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER
app.config["MAX_CONTENT_LENGTH"] = 64 * 1024 * 1024
app.secret_key = os.environ.get("SECRET_KEY", "dev-change-me")

os.makedirs(UPLOAD_FOLDER, exist_ok=True)
os.makedirs(STATIC_FOLDER, exist_ok=True)


def unique_filename(filename):
    base, ext = os.path.splitext(filename)
    candidate = filename
    counter = 1

    while os.path.exists(os.path.join(UPLOAD_FOLDER, candidate)):
        candidate = f"{base}_{counter}{ext}"
        counter += 1

    return candidate


def safe_join(root, filename):
    if not filename or "\0" in filename:
        return None

    filename = filename.replace("\\", "/")

    if filename.startswith("/"):
        return None

    parts = filename.split("/")
    if any(part in ("", ".") or part == ".." for part in parts):
        return None

    root_real = os.path.realpath(root)
    full_path = os.path.realpath(os.path.join(root_real, filename))

    if full_path == root_real or not full_path.startswith(root_real + os.sep):
        return None

    if not os.path.isfile(full_path):
        return None

    return full_path


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/downloads")
def downloads():
    uploaded_files = []
    static_files = []

    if os.path.isdir(UPLOAD_FOLDER):
        uploaded_files = sorted(
            f for f in os.listdir(UPLOAD_FOLDER)
            if os.path.isfile(os.path.join(UPLOAD_FOLDER, f))
        )

    if os.path.isdir(STATIC_FOLDER):
        static_files = sorted(
            f for f in os.listdir(STATIC_FOLDER)
            if os.path.isfile(os.path.join(STATIC_FOLDER, f))
        )

    return render_template(
        "downloads.html",
        uploaded_files=uploaded_files,
        static_files=static_files,
    )


@app.route("/fileupload", methods=["GET", "POST"])
def upload():
    if request.method == "GET":
        return redirect(url_for("downloads"))

    file = request.files.get("file")

    if file is None or file.filename == "":
        flash("Please select a file to upload.", "error")
        return redirect(url_for("downloads"))

    filename = secure_filename(file.filename)

    if not filename:
        flash("Invalid file name.", "error")
        return redirect(url_for("downloads"))

    filename = unique_filename(filename)
    file.save(os.path.join(UPLOAD_FOLDER, filename))

    flash(f"File uploaded successfully: {filename}", "success")
    return redirect(url_for("downloads"))


@app.route("/download", methods=["GET"])
def download():
    filename = request.args.get("file", "")

    if not filename:
        abort(404)

    for root in (UPLOAD_FOLDER, STATIC_FOLDER):
        path = safe_join(root, filename)
        if path:
            return send_file(path, as_attachment=True)

    abort(404)


if __name__ == "__main__":
    app.run(debug=True)
