import os
import re
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import uuid4

from flask import Flask, redirect, render_template, request, send_from_directory, url_for
from werkzeug.exceptions import NotFound
from werkzeug.utils import secure_filename

app = Flask(__name__)
app.config.from_mapping(
    UPLOAD_FOLDER=str(Path(app.instance_path) / "uploads"),
    MAX_CONTENT_LENGTH=16 * 1024 * 1024,
)
app.config.from_prefixed_env()

STORED_NAME = re.compile(r"[0-9a-f]{32}_(?P<filename>[A-Za-z0-9_.-]{1,120})")


def render_portal(*, error=None, status=200):
    files = []
    for path in Path(app.config["UPLOAD_FOLDER"]).glob("*"):
        match = STORED_NAME.fullmatch(path.name)
        if match and path.is_file():
            files.append((path.name, match["filename"]))

    files.sort(key=lambda file: (file[1].casefold(), file[0]))
    uploaded = request.args.get("uploaded")
    uploaded_name = next((name for key, name in files if key == uploaded), None)
    return render_template(
        "downloads.html", files=files, error=error, uploaded_name=uploaded_name
    ), status


@app.get("/")
def index():
    return render_portal()


@app.post("/fileupload")
def upload():
    file = request.files.get("file")
    if file is None or not file.filename:
        return render_portal(error="Choose a file to upload.", status=400)

    filename = secure_filename(file.filename) or "file"
    if len(filename) > 120:
        return render_portal(
            error="Choose a file with a name of 120 characters or fewer.", status=400
        )

    directory = Path(app.config["UPLOAD_FOLDER"])
    directory.mkdir(parents=True, exist_ok=True)
    stored_name = f"{uuid4().hex}_{filename}"
    pending = NamedTemporaryFile(dir=directory, prefix=".upload-", delete=False)
    pending_path = Path(pending.name)
    try:
        with pending:
            file.save(pending)
        os.replace(pending_path, directory / stored_name)
    finally:
        pending_path.unlink(missing_ok=True)

    return redirect(url_for("index", uploaded=stored_name), code=303)


@app.get("/download")
def download():
    stored_name = request.args.get("file", "")
    match = STORED_NAME.fullmatch(stored_name)
    if not match:
        return render_portal(error="Choose a file from the download list.", status=400)

    try:
        response = send_from_directory(
            Path(app.config["UPLOAD_FOLDER"]).resolve(),
            stored_name,
            as_attachment=True,
            download_name=match["filename"],
            mimetype="application/octet-stream",
        )
    except NotFound:
        return render_portal(error="This file is no longer available.", status=404)

    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@app.errorhandler(413)
def upload_too_large(_error):
    return render_portal(
        error="The upload exceeds the request size limit.", status=413
    )


if __name__ == "__main__":
    app.run()
