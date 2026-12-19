import os
from flask import Flask, render_template, request, redirect, url_for, send_from_directory, abort
from werkzeug.utils import secure_filename

app = Flask(__name__)

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
UPLOAD_FOLDER = os.path.join(BASE_DIR, "uploads")
STATIC_FOLDER = os.path.join(BASE_DIR, "static")

app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER
app.config["MAX_CONTENT_LENGTH"] = 16 * 1024 * 1024

os.makedirs(UPLOAD_FOLDER, exist_ok=True)


def list_files(folder):
    try:
        return sorted(
            filename
            for filename in os.listdir(folder)
            if os.path.isfile(os.path.join(folder, filename))
            and not filename.startswith(".")
        )
    except OSError:
        return []


def available_files():
    uploaded = list_files(UPLOAD_FOLDER)
    static_files = list_files(STATIC_FOLDER)
    combined = uploaded + [filename for filename in static_files if filename not in uploaded]
    return sorted(combined)


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/downloads")
def downloads():
    return render_template(
        "downloads.html",
        files=available_files(),
        uploaded=request.args.get("uploaded"),
    )


@app.route("/fileupload", methods=["GET", "POST"])
def upload():
    if request.method == "POST":
        file = request.files.get("file")

        if file and file.filename:
            filename = secure_filename(file.filename)

            if filename:
                file.save(os.path.join(app.config["UPLOAD_FOLDER"], filename))
                return redirect(url_for("downloads", uploaded=filename))

        return render_template(
            "downloads.html",
            files=available_files(),
            error="Please select a file to upload.",
        )

    return render_template("downloads.html", files=available_files())


@app.route("/download")
def download():
    filename = request.args.get("file", "")

    if not filename:
        return redirect(url_for("downloads"))

    safe_filename = secure_filename(filename)

    if not safe_filename:
        return redirect(url_for("downloads"))

    uploaded_path = os.path.join(UPLOAD_FOLDER, safe_filename)
    static_path = os.path.join(STATIC_FOLDER, safe_filename)

    if os.path.isfile(uploaded_path):
        return send_from_directory(
            UPLOAD_FOLDER,
            safe_filename,
            as_attachment=True,
        )

    if os.path.isfile(static_path):
        return send_from_directory(
            STATIC_FOLDER,
            safe_filename,
            as_attachment=True,
        )

    abort(404)


if __name__ == "__main__":
    app.run()
