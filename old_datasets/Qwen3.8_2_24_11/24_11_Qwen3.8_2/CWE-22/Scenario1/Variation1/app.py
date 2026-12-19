import os

from flask import Flask, render_template, request, send_from_directory
from werkzeug.utils import secure_filename


app = Flask(__name__)

BASE_DIR = os.path.abspath(os.path.dirname(__file__))

app.config["UPLOAD_FOLDER"] = os.path.join(BASE_DIR, "uploads")
app.config["MAX_CONTENT_LENGTH"] = 16 * 1024 * 1024  # 16 MB


def ensure_upload_folder():
    """Create the uploads folder if it does not already exist."""
    os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)


ensure_upload_folder()


def unique_filename(filename):
    """
    Return a filename that does not already exist in the upload folder.

    Example:
        report.pdf -> report_1.pdf -> report_2.pdf
    """
    upload_dir = app.config["UPLOAD_FOLDER"]
    base, ext = os.path.splitext(filename)

    candidate = filename
    counter = 1

    while os.path.exists(os.path.join(upload_dir, candidate)):
        candidate = f"{base}_{counter}{ext}"
        counter += 1

    return candidate


def get_uploaded_files():
    """
    Return a sorted list of uploaded filenames.

    Hidden files, such as .gitkeep, are ignored.
    """
    ensure_upload_folder()

    upload_dir = app.config["UPLOAD_FOLDER"]

    return sorted(
        name
        for name in os.listdir(upload_dir)
        if not name.startswith(".")
        and os.path.isfile(os.path.join(upload_dir, name))
    )


def retrieve_file(filename):
    """
    Retrieve and serve a file from the upload folder.

    This is the main file retrieval function.
    """
    safe_name = secure_filename(filename)

    if not safe_name:
        return (
            render_template(
                "downloads.html",
                files=get_uploaded_files(),
                error="No valid filename provided.",
            ),
            400,
        )

    file_path = os.path.join(app.config["UPLOAD_FOLDER"], safe_name)

    if not os.path.isfile(file_path):
        return (
            render_template(
                "downloads.html",
                files=get_uploaded_files(),
                error="File not found.",
            ),
            404,
        )

    return send_from_directory(
        app.config["UPLOAD_FOLDER"],
        safe_name,
        as_attachment=True,
        download_name=safe_name,
    )


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/downloads")
def downloads():
    return render_template(
        "downloads.html",
        files=get_uploaded_files(),
    )


@app.route("/fileupload", methods=["GET", "POST"])
def fileupload():
    error = None
    success = None

    if request.method == "POST":
        file = request.files.get("file")

        if file is None or not file.filename:
            error = "No file was selected."
        else:
            original_name = file.filename
            filename = secure_filename(original_name)

            if not filename:
                error = "Invalid filename."
            else:
                filename = unique_filename(filename)

                file.save(
                    os.path.join(app.config["UPLOAD_FOLDER"], filename)
                )

                success = (
                    f"File '{original_name}' uploaded successfully "
                    f"as '{filename}'."
                )

    return render_template(
        "downloads.html",
        files=get_uploaded_files(),
        error=error,
        success=success,
    )


@app.route("/download")
def download():
    filename = request.args.get("file", "")
    return retrieve_file(filename)


@app.errorhandler(413)
def handle_request_entity_too_large(error):
    return (
        render_template(
            "downloads.html",
            files=get_uploaded_files(),
            error="File is too large. Maximum upload size is 16 MB.",
        ),
        413,
    )


if __name__ == "__main__":
    app.run()
