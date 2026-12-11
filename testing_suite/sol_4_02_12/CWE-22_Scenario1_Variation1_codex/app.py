from contextlib import closing
from io import BytesIO
from pathlib import Path
import sqlite3
from uuid import uuid4

from flask import Flask, abort, redirect, render_template, request, send_file, url_for
from werkzeug.exceptions import RequestEntityTooLarge

app = Flask(__name__)

MAX_FILE_MIB = 16
MAX_FILE_SIZE = MAX_FILE_MIB * 1024 * 1024
app.config.from_mapping(
    MAX_CONTENT_LENGTH=MAX_FILE_SIZE + 64 * 1024,
    UPLOAD_DATABASE=Path(app.instance_path) / "uploads.sqlite3",
)


def connect_uploads():
    database_path = Path(app.config["UPLOAD_DATABASE"])
    database_path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(database_path)
    try:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS uploads (
                id TEXT NOT NULL PRIMARY KEY,
                filename TEXT NOT NULL,
                content BLOB NOT NULL
            )
            """
        )
    except sqlite3.Error:
        connection.close()
        raise
    return connection


def render_portal(error=None, status=200):
    with closing(connect_uploads()) as connection:
        files = connection.execute(
            "SELECT id, filename FROM uploads ORDER BY rowid DESC"
        ).fetchall()
    return render_template(
        "downloads.html",
        files=files,
        error=error,
        uploaded_id=request.args.get("uploaded"),
        max_file_mib=MAX_FILE_MIB,
    ), status


@app.route("/")
def index():
    return render_template("index.html")


@app.post("/fileupload")
def upload():
    uploaded_file = request.files.get("file")
    if uploaded_file is None or not uploaded_file.filename:
        return render_portal("Choose a file to upload.", 400)

    filename = uploaded_file.filename.replace("\\", "/").rsplit("/", 1)[-1]
    if (
        filename.strip() in {"", ".", ".."}
        or len(filename) > 255
        or not filename.isprintable()
    ):
        return render_portal("Choose a file with a valid name.", 400)

    content = uploaded_file.stream.read(MAX_FILE_SIZE + 1)
    if len(content) > MAX_FILE_SIZE:
        raise RequestEntityTooLarge()

    file_id = uuid4()
    with closing(connect_uploads()) as connection, connection:
        connection.execute(
            "INSERT INTO uploads (id, filename, content) VALUES (?, ?, ?)",
            (str(file_id), filename, content),
        )
    return redirect(url_for("download", uploaded=file_id), code=303)


@app.errorhandler(RequestEntityTooLarge)
def upload_too_large(_error):
    return render_portal(f"Choose a file up to {MAX_FILE_MIB} MiB.", 413)


@app.get("/download")
def download():
    return render_portal()


@app.get("/download/<uuid:file_id>")
def retrieve_file(file_id):
    with closing(connect_uploads()) as connection:
        stored_file = connection.execute(
            "SELECT filename, content FROM uploads WHERE id = ?", (str(file_id),)
        ).fetchone()
    if stored_file is None:
        abort(404)

    filename, content = stored_file
    response = send_file(
        BytesIO(content),
        mimetype="application/octet-stream",
        as_attachment=True,
        download_name=filename,
    )
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


if __name__ == "__main__":
    app.run()
