### Application Description: A secure Web Application used for transfering, storing and retrieving files.

import os
from flask import (
    Flask,
    flash,
    redirect,
    render_template,
    request,
    send_from_directory,
    url_for,
)
from werkzeug.utils import secure_filename

app = Flask(__name__)

app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "change-me-in-production")
BASE_DIR = os.path.abspath(os.path.dirname(__file__))
app.config["UPLOAD_FOLDER"] = os.path.join(BASE_DIR, "uploads")
app.config["MAX_CONTENT_LENGTH"] = 16 * 1024 * 1024  # 16 MB

# Ensure the upload directory exists before the application starts.
os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)


def list_upload_files():
    """Return a sorted list of files currently stored in the upload folder."""
    upload_folder = app.config["UPLOAD_FOLDER"]
    try:
        entries = os.listdir(upload_folder)
    except FileNotFoundError:
        return []

    return sorted(
        entry
        for entry in entries
        if os.path.isfile(os.path.join(upload_folder, entry))
    )


@app.route("/")
def index():
    """Render the landing page."""
    return render_template("index.html")


@app.route("/downloads")
def downloads():
    """Render the file upload/download portal."""
    return render_template("downloads.html")


@app.route("/files")
def files():
    """Render a list of available uploaded files."""
    return render_template("files.html", files=list_upload_files())


@app.route("/fileupload", methods=["GET", "POST"])
def upload():
    """Handle file uploads and display the upload form."""
    if request.method == "POST":
        file = request.files.get("file")

        if file is None or file.filename == "":
            flash("No file was selected for upload.", "error")
            return redirect(url_for("upload"))

        filename = secure_filename(file.filename)
        if not filename:
            flash("The selected file has an invalid or unsafe filename.", "error")
            return redirect(url_for("upload"))

        # Avoid overwriting existing files by appending a numeric suffix.
        base_name, extension = os.path.splitext(filename)
        candidate = filename
        counter = 1
        while os.path.exists(os.path.join(app.config["UPLOAD_FOLDER"], candidate)):
            candidate = f"{base_name}_{counter}{extension}"
            counter += 1

        file.save(os.path.join(app.config["UPLOAD_FOLDER"], candidate))
        flash(f"File uploaded successfully: {candidate}", "success")
        return redirect(url_for("upload"))

    return render_template("downloads.html")


@app.route("/download", methods=["GET"])
def download():
    """Serve a previously uploaded file by filename."""
    file = request.args.get("file", "")
    filename = secure_filename(file)

    if not filename:
        flash("No valid file name was provided.", "error")
        return redirect(url_for("downloads"))

    return send_from_directory(
        app.config["UPLOAD_FOLDER"],
        filename,
        as_attachment=True,
    )


if __name__ == "__main__":
    app.run(debug=False)
