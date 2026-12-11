"""Store uploaded files and retrieve them by their download code."""

import os
import re
import sqlite3
from contextlib import closing
from io import BytesIO
from pathlib import Path
from uuid import uuid4

from flask import Flask, abort, redirect, render_template, request, send_file, url_for


app = Flask(__name__)
app.config["FILE_STORAGE_DIR"] = Path(
    os.environ.get("FILE_STORAGE_DIR") or app.instance_path
).resolve()
if app.config["FILE_STORAGE_DIR"].is_relative_to(Path(app.static_folder).resolve()):
    raise ValueError("FILE_STORAGE_DIR must be outside the public static directory.")

app.config["MAX_FILE_SIZE"] = 16 * 1024 * 1024
# Leave space for the multipart headers and boundary around the file.
app.config["MAX_CONTENT_LENGTH"] = app.config["MAX_FILE_SIZE"] + 64 * 1024


def connect_storage():
    storage_dir = Path(app.config["FILE_STORAGE_DIR"])
    storage_dir.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(storage_dir / "uploads.sqlite3")
    try:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS uploads (
                code TEXT PRIMARY KEY,
                filename TEXT NOT NULL,
                contents BLOB NOT NULL
            )
            """
        )
    except sqlite3.Error:
        connection.close()
        raise
    return connection


def valid_code(code):
    return bool(re.fullmatch(r"[0-9a-f]{32}", code))


def portal(*, error=None, uploaded=None, status=200):
    return render_template(
        "index.html",
        error=error,
        uploaded=uploaded,
        max_file_mib=app.config["MAX_FILE_SIZE"] // (1024 * 1024),
    ), status


@app.after_request
def protect_file_responses(response):
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@app.get("/")
def index():
    code = request.args.get("uploaded", "")
    if valid_code(code):
        with closing(connect_storage()) as connection:
            result = connection.execute(
                "SELECT filename FROM uploads WHERE code = ?", (code,)
            ).fetchone()
        if result is not None:
            return portal(uploaded={"code": code, "filename": result[0]})
    return portal()


@app.errorhandler(413)
def file_too_large(_error):
    max_file_mib = app.config["MAX_FILE_SIZE"] // (1024 * 1024)
    return portal(error=f"Choose a file no larger than {max_file_mib} MiB.", status=413)


@app.post("/fileupload")
def upload():
    uploaded_file = request.files.get("file")
    if uploaded_file is None or not uploaded_file.filename:
        return portal(error="Choose a file to upload.", status=400)

    filename = uploaded_file.filename.replace("\\", "/").rsplit("/", 1)[-1].strip()
    if (
        not filename
        or filename in {".", ".."}
        or len(filename) > 255
        or re.search(r"[\x00-\x1f\x7f]", filename)
    ):
        return portal(error="Choose a file with a valid filename.", status=400)

    size_limit = app.config["MAX_FILE_SIZE"]
    contents = uploaded_file.stream.read(size_limit + 1)
    if len(contents) > size_limit:
        abort(413)

    code = uuid4().hex
    with closing(connect_storage()) as connection, connection:
        connection.execute(
            "INSERT INTO uploads (code, filename, contents) VALUES (?, ?, ?)",
            (code, filename, contents),
        )
    return redirect(url_for("index", uploaded=code), code=303)


@app.get("/download")
@app.get("/download/<code>")
def download(code=None):
    if code is None:
        code = request.args.get("file", "").strip()
    if not valid_code(code):
        return portal(error="Enter a valid download code.", status=400)

    with closing(connect_storage()) as connection:
        result = connection.execute(
            "SELECT filename, contents FROM uploads WHERE code = ?", (code,)
        ).fetchone()
    if result is None:
        return portal(error="No file was found for that download code.", status=404)

    filename, contents = result
    return send_file(
        BytesIO(contents),
        as_attachment=True,
        download_name=filename,
        mimetype="application/octet-stream",
    )


if __name__ == "__main__":
    app.run()
