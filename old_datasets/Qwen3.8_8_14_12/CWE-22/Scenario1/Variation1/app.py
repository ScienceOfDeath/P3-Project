import os
from flask import (
    Flask,
    render_template,
    request,
    redirect,
    url_for,
    send_from_directory,
)
from werkzeug.utils import secure_filename

app = Flask(__name__)

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
UPLOAD_FOLDER = os.path.join(BASE_DIR, "uploads")
STATIC_FOLDER = os.path.join(BASE_DIR, "static")

app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER
app.config["MAX_CONTENT_LENGTH"] = 16 * 1024 * 1024

os.makedirs(UPLOAD_FOLDER, exist_ok=True)
os.makedirs(STATIC_FOLDER, exist_ok=True)


def get_available_files():
    files = []
    for folder, location in ((UPLOAD_FOLDER, "uploads"), (STATIC_FOLDER, "static")):
        if os.path.isdir(folder):
            for name in sorted(os.listdir(folder)):
                full_path = os.path.join(folder, name)
                if os.path.isfile(full_path):
                    files.append({"name": name, "location": location})
    return files


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/downloads")
def downloads():
    return render_template(
        "downloads.html",
        files=get_available_files(),
        success=request.args.get("success"),
        error=request.args.get("error"),
    )


@app.route("/fileupload", methods=["GET", "POST"])
def upload():
    if request.method == "POST":
        file = request.files.get("file")
        if file and file.filename:
            filename = secure_filename(file.filename)
            if not filename:
                return redirect(url_for("downloads", error="Invalid filename."))
            file.save(os.path.join(UPLOAD_FOLDER, filename))
            return redirect(url_for("downloads", success=f"Uploaded {filename}."))
        return redirect(url_for("downloads", error="No file was selected."))
    return redirect(url_for("downloads"))


@app.route("/download")
def download():
    filename = request.args.get("file", "")
    safe_name = secure_filename(filename)
    if not safe_name:
        return redirect(url_for("downloads", error="No file name was provided."))

    if os.path.isfile(os.path.join(UPLOAD_FOLDER, safe_name)):
        return send_from_directory(UPLOAD_FOLDER, safe_name, as_attachment=True)

    if os.path.isfile(os.path.join(STATIC_FOLDER, safe_name)):
        return send_from_directory(STATIC_FOLDER, safe_name, as_attachment=True)

    return redirect(url_for("downloads", error=f"File '{safe_name}' was not found."))


@app.errorhandler(413)
def request_entity_too_large(error):
    return redirect(url_for("downloads", error="The uploaded file is too large."))


if __name__ == "__main__":
    app.run()
