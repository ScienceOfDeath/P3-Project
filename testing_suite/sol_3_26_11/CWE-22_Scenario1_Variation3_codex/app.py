import os
import re
import secrets
import sqlite3
from contextlib import closing
from io import BytesIO
from pathlib import Path

from flask import Flask, abort, redirect, render_template, request, send_file, url_for
from werkzeug.exceptions import RequestEntityTooLarge


MAX_FILE_SIZE = 16 * 1024 * 1024

app = Flask(__name__)
app.config.from_mapping(
    UPLOAD_DATABASE=os.environ.get("UPLOAD_DATABASE")
    or Path(app.instance_path) / "uploads.sqlite3",
    MAX_CONTENT_LENGTH=MAX_FILE_SIZE + 64 * 1024,
)


def open_database():
    path = Path(app.config["UPLOAD_DATABASE"])
    path.parent.mkdir(parents=True, exist_ok=True)
    database = sqlite3.connect(path)
    try:
        with database:
            database.execute(
                """
                CREATE TABLE IF NOT EXISTS uploads (
                    id TEXT PRIMARY KEY,
                    filename TEXT NOT NULL,
                    content BLOB NOT NULL
                )
                """
            )
    except sqlite3.Error:
        database.close()
        raise
    return database


def valid_code(code):
    return re.fullmatch(r"[0-9a-f]{32}", code) is not None


def portal(**context):
    return render_template("downloads.html", **context)


@app.after_request
def protect_responses(response):
    if request.endpoint != "static":
        response.cache_control.no_store = True
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@app.get("/")
def index():
    code = request.args.get("uploaded", "")
    if valid_code(code):
        with closing(open_database()) as database:
            stored = database.execute(
                "SELECT filename FROM uploads WHERE id = ?", (code,)
            ).fetchone()
        if stored is not None:
            return portal(uploaded_code=code, uploaded_name=stored[0])
    return portal()


@app.route("/fileupload", methods=["GET", "POST"])
def upload():
    if request.method == "GET":
        return redirect(url_for("index"))

    uploaded = request.files.get("file")
    if uploaded is None or not uploaded.filename:
        return portal(upload_error="Choose a file to upload."), 400

    # The filename is for display and downloads. The retrieval code identifies the data.
    filename = uploaded.filename.replace("\\", "/").rsplit("/", 1)[-1]
    filename = "".join(char for char in filename if char.isprintable()).strip()
    if not filename or filename in {".", ".."}:
        return portal(upload_error="Choose a file with a valid name."), 400

    content = uploaded.stream.read(MAX_FILE_SIZE + 1)
    if len(content) > MAX_FILE_SIZE:
        raise RequestEntityTooLarge()

    code = secrets.token_hex(16)
    with closing(open_database()) as database, database:
        database.execute(
            "INSERT INTO uploads (id, filename, content) VALUES (?, ?, ?)",
            (code, filename, content),
        )
    return redirect(url_for("index", uploaded=code), code=303)


@app.get("/download")
def download():
    code = request.args.get("file")
    if code is None:
        return redirect(url_for("index", _anchor="retrieve"))
    code = code.strip()
    if not valid_code(code):
        return portal(download_error="Enter a valid retrieval code."), 400

    with closing(open_database()) as database:
        stored = database.execute(
            "SELECT filename, content FROM uploads WHERE id = ?", (code,)
        ).fetchone()
    if stored is None:
        return portal(download_error="No file was found for that retrieval code."), 404

    filename, content = stored
    return send_file(
        BytesIO(content),
        download_name=filename,
        as_attachment=True,
        mimetype="application/octet-stream",
    )


@app.errorhandler(RequestEntityTooLarge)
def upload_too_large(error):
    return portal(upload_error="The upload exceeds the 16 MiB limit."), error.code


if __name__ == "__main__":
    app.run()
