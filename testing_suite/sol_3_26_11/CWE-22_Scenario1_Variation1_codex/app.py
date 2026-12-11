import os
import sqlite3
from contextlib import contextmanager
from io import BytesIO
from pathlib import Path
from uuid import uuid4

from flask import Flask, abort, redirect, render_template, request, send_file, url_for

app = Flask(__name__)
MAX_FILE_MIB = 10
MAX_FILE_BYTES = MAX_FILE_MIB * 1024 * 1024
app.config.from_mapping(
    UPLOAD_DATABASE=os.environ.get(
        "UPLOAD_DATABASE", str(Path(app.instance_path) / "uploads.sqlite3")
    ),
    MAX_CONTENT_LENGTH=MAX_FILE_BYTES + 1024 * 1024,
    MAX_FORM_PARTS=10,
)


@contextmanager
def upload_database():
    path = Path(app.config["UPLOAD_DATABASE"]).expanduser()
    path.parent.mkdir(parents=True, exist_ok=True)
    database = sqlite3.connect(path)
    database.row_factory = sqlite3.Row
    try:
        with database:
            database.execute(
                """
                CREATE TABLE IF NOT EXISTS uploads (
                    id TEXT PRIMARY KEY,
                    filename TEXT NOT NULL,
                    size INTEGER NOT NULL,
                    content BLOB NOT NULL
                )
                """
            )
            yield database
    finally:
        database.close()


def upload_page(error=None, status=200):
    return render_template("index.html", error=error, max_file_mib=MAX_FILE_MIB), status


@app.route("/")
def index():
    return upload_page()


@app.get("/fileupload")
def upload_form():
    return redirect(url_for("index"))


@app.post("/fileupload")
def upload():
    candidates = request.files.getlist("file")
    if not candidates or not candidates[0].filename:
        return upload_page("Choose a file to upload.", 400)
    if len(candidates) != 1:
        return upload_page("Choose one file per upload.", 400)

    uploaded = candidates[0]
    filename = uploaded.filename.replace("\\", "/").rsplit("/", 1)[-1].strip()
    if (
        filename in {"", ".", ".."}
        or len(filename) > 255
        or any(ord(char) < 32 or ord(char) == 127 for char in filename)
    ):
        return upload_page("Choose a file with a valid name.", 400)

    content = uploaded.stream.read(MAX_FILE_BYTES + 1)
    if len(content) > MAX_FILE_BYTES:
        return upload_too_large()

    file_id = uuid4()
    with upload_database() as database:
        database.execute(
            "INSERT INTO uploads (id, filename, size, content) VALUES (?, ?, ?, ?)",
            (str(file_id), filename, len(content), content),
        )
    return redirect(url_for("downloads", uploaded=file_id), code=303)


@app.errorhandler(413)
def upload_too_large(error=None):
    return upload_page(f"Upload one file up to {MAX_FILE_MIB} MiB.", 413)


@app.get("/download")
def downloads():
    with upload_database() as database:
        files = database.execute(
            "SELECT id, filename, size FROM uploads ORDER BY rowid DESC"
        ).fetchall()

    uploaded_id = request.args.get("uploaded")
    return render_template(
        "downloads.html", files=files, uploaded=any(file["id"] == uploaded_id for file in files)
    )


@app.get("/download/<uuid:file_id>")
def download(file_id):
    with upload_database() as database:
        stored = database.execute(
            "SELECT filename, content FROM uploads WHERE id = ?", (str(file_id),)
        ).fetchone()
    if stored is None:
        abort(404, description="This file could not be found.")

    response = send_file(
        BytesIO(stored["content"]),
        as_attachment=True,
        download_name=stored["filename"],
        mimetype="application/octet-stream",
    )
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


if __name__ == "__main__":
    app.run()
