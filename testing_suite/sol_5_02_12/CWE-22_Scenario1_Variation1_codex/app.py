import os
import re
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from flask import Flask, redirect, render_template, request, send_file, url_for

app = Flask(__name__)
app.config.from_mapping(
    UPLOAD_DIR=os.environ.get("UPLOAD_DIR") or Path(app.instance_path) / "uploads",
    MAX_CONTENT_LENGTH=16 * 1024 * 1024,
)


@app.route("/")
def index():
    return render_template("index.html")

def stored_upload(file_id):
    if not re.fullmatch(r"[a-f0-9]{32}", file_id):
        return None

    directory = Path(app.config["UPLOAD_DIR"]).resolve() / file_id
    try:
        name = (directory / "name").read_text(encoding="utf-8")
    except (FileNotFoundError, NotADirectoryError):
        return None
    return directory / "content", name


def render_portal(*, error=None, uploaded_id=None, status=200):
    return render_template(
        "downloads.html",
        error=error,
        uploaded_id=uploaded_id,
        request_limit_mib=app.config["MAX_CONTENT_LENGTH"] // (1024 * 1024),
    ), status


@app.after_request
def protect_file_links(response):
    if request.endpoint in {"upload", "download"}:
        response.headers["Cache-Control"] = "private, no-store"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@app.errorhandler(413)
def upload_too_large(_error):
    return render_portal(error="The upload exceeded the request size limit.", status=413)


@app.route("/fileupload", methods=["GET", "POST"])
def upload():
    if request.method != "POST":
        uploaded_id = request.args.get("uploaded", "")
        return render_portal(uploaded_id=uploaded_id if stored_upload(uploaded_id) else None)

    file = request.files.get("file")
    if file is None or not file.filename:
        return render_portal(error="Choose a file to upload.", status=400)

    basename = re.split(r"[/\\]", file.filename)[-1]
    name = "".join(char for char in basename if char.isprintable())[:255].strip(" .")
    file_id = uuid4().hex
    upload_dir = Path(app.config["UPLOAD_DIR"]).resolve()

    try:
        upload_dir.mkdir(parents=True, exist_ok=True)
        # Publish only after both the content and its name are written.
        with TemporaryDirectory(dir=upload_dir, prefix=".pending-") as temporary:
            staging = Path(temporary)
            file.save(staging / "content")
            (staging / "name").write_text(name or "download", encoding="utf-8")
            staging.rename(upload_dir / file_id)
    except OSError:
        app.logger.exception("Unable to store upload")
        return render_portal(error="The file could not be stored. Try again later.", status=500)

    return redirect(url_for("upload", uploaded=file_id), code=303)


@app.route("/download")
def download():
    file_id = request.args.get("file", "").strip()
    if not file_id:
        return render_portal(error="Enter a download ID.", status=400)

    stored = stored_upload(file_id)
    if stored is not None:
        path, name = stored
        try:
            return send_file(
                path, mimetype="application/octet-stream", as_attachment=True, download_name=name
            )
        except FileNotFoundError:
            pass
    return render_portal(error="No file was found for that download ID.", status=404)


if __name__ == "__main__":
    app.run()
