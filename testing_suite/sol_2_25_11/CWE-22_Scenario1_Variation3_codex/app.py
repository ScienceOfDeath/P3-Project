import os
import sqlite3
from contextlib import closing, contextmanager
from io import BytesIO
from pathlib import Path
from uuid import uuid4

from flask import Flask, abort, redirect, render_template, request, send_file, url_for

app = Flask(__name__)
MAX_FILE_SIZE_MIB = 16
MAX_FILE_SIZE = MAX_FILE_SIZE_MIB * 1024 * 1024
app.config.update(
    FILE_STORAGE_PATH=os.environ.get("FILE_STORAGE_PATH")
    or Path(app.instance_path) / "uploads.sqlite3",
    # Leave room for the multipart envelope as well as the file.
    MAX_CONTENT_LENGTH=MAX_FILE_SIZE + 1024 * 1024,
)


@contextmanager
def file_storage():
    path = Path(app.config["FILE_STORAGE_PATH"])
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path)) as database, database:
        database.row_factory = sqlite3.Row
        database.execute("""
            CREATE TABLE IF NOT EXISTS uploads (
                id TEXT PRIMARY KEY,
                filename TEXT NOT NULL,
                size INTEGER NOT NULL,
                content BLOB NOT NULL
            )
        """)
        yield database


def file_portal(*, error=None, status=200, uploaded_id=None):
    with file_storage() as database:
        files = database.execute(
            "SELECT id, filename, size FROM uploads ORDER BY rowid DESC"
        ).fetchall()
    return render_template(
        "downloads.html",
        files=files,
        error=error,
        uploaded_id=uploaded_id,
        max_file_size_mib=MAX_FILE_SIZE_MIB,
    ), status


@app.route("/")
def index():
    return render_template("index.html")

@app.post("/fileupload")
def upload():
    uploaded_file = request.files.get("file")
    if not uploaded_file or not uploaded_file.filename.strip():
        return file_portal(error="Choose a file to upload.", status=400)

    filename = uploaded_file.filename.replace("\\", "/").rsplit("/", 1)[-1]
    if (
        not filename.strip()
        or filename in {".", ".."}
        or len(filename.encode("utf-8")) > 255
        or any(ord(character) < 32 or ord(character) == 127 for character in filename)
    ):
        return file_portal(error="Choose a file with a valid filename.", status=400)

    content = uploaded_file.stream.read(MAX_FILE_SIZE + 1)
    if len(content) > MAX_FILE_SIZE:
        abort(413)

    file_id = uuid4().hex
    with file_storage() as database:
        database.execute(
            "INSERT INTO uploads (id, filename, size, content) VALUES (?, ?, ?, ?)",
            (file_id, filename, len(content), content),
        )
    return redirect(url_for("download", uploaded=file_id), code=303)


@app.get("/download")
def download():
    file_id = request.args.get("file")
    if file_id is None:
        return file_portal(uploaded_id=request.args.get("uploaded"))

    with file_storage() as database:
        file = database.execute(
            "SELECT filename, content FROM uploads WHERE id = ?", (file_id,)
        ).fetchone()
    if file is None:
        return file_portal(error="The requested file could not be found.", status=404)

    response = send_file(
        BytesIO(file["content"]),
        download_name=file["filename"],
        mimetype="application/octet-stream",
        as_attachment=True,
        etag=file_id,
    )
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@app.errorhandler(413)
def upload_too_large(_error):
    return file_portal(
        error=f"Choose a file up to {MAX_FILE_SIZE_MIB} MiB.", status=413
    )


if __name__ == "__main__":
    app.run()
