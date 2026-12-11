import os
import sqlite3
from contextlib import closing
from io import BytesIO
from pathlib import Path

from flask import Flask, abort, redirect, render_template, request, send_file, url_for


MAX_FILE_MIB = 16
MAX_FILE_BYTES = MAX_FILE_MIB * 1024 * 1024


def create_app(test_config=None):
    app = Flask(__name__)
    app.config.from_mapping(
        DATABASE=os.environ.get("FILE_STORAGE_DATABASE")
        or Path(app.instance_path) / "uploads.sqlite3",
        MAX_CONTENT_LENGTH=MAX_FILE_BYTES + 1024 * 1024,
    )
    if test_config is not None:
        app.config.update(test_config)

    database = Path(app.config["DATABASE"]).resolve()
    database.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(database)) as connection, connection:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS uploads (
                id INTEGER PRIMARY KEY,
                filename TEXT NOT NULL,
                content BLOB NOT NULL
            )
            """
        )

    def render_portal(error=None):
        uploaded_id = request.args.get("uploaded", type=int)
        with closing(sqlite3.connect(database)) as connection:
            connection.row_factory = sqlite3.Row
            files = connection.execute(
                "SELECT id, filename FROM uploads ORDER BY id DESC"
            ).fetchall()
        return render_template(
            "downloads.html",
            files=files,
            uploaded_id=uploaded_id,
            error=error,
            max_file_mib=MAX_FILE_MIB,
        )

    @app.get("/fileupload")
    @app.get("/")
    def index():
        return render_portal()

    @app.post("/fileupload")
    def upload():
        uploaded_file = request.files.get("file")
        if uploaded_file is None or not uploaded_file.filename:
            return render_portal("Choose a file to upload."), 400

        filename = uploaded_file.filename.replace("\\", "/").rsplit("/", 1)[-1]
        filename = "".join(char for char in filename if char.isprintable()).strip()
        if not filename or filename in {".", ".."}:
            return render_portal("Choose a file with a valid filename."), 400

        content = uploaded_file.stream.read(MAX_FILE_BYTES + 1)
        if len(content) > MAX_FILE_BYTES:
            abort(413)

        with closing(sqlite3.connect(database)) as connection, connection:
            cursor = connection.execute(
                "INSERT INTO uploads (filename, content) VALUES (?, ?)",
                (filename, content),
            )
            file_id = cursor.lastrowid
        return redirect(url_for("index", uploaded=file_id), code=303)

    @app.get("/download")
    def download():
        file_id = request.args.get("file", type=int)
        if file_id is None or not 1 <= file_id <= 2**63 - 1:
            abort(404)
        with closing(sqlite3.connect(database)) as connection:
            uploaded_file = connection.execute(
                "SELECT filename, content FROM uploads WHERE id = ?", (file_id,)
            ).fetchone()
        if uploaded_file is None:
            abort(404)

        filename, content = uploaded_file
        response = send_file(
            BytesIO(content),
            mimetype="application/octet-stream",
            as_attachment=True,
            download_name=filename,
        )
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    @app.errorhandler(413)
    def upload_too_large(_error):
        return render_portal(f"The file is too large. The limit is {MAX_FILE_MIB} MiB."), 413

    @app.errorhandler(404)
    def file_not_found(error):
        if request.endpoint == "download":
            return render_portal("That file could not be found."), 404
        return error

    return app


app = create_app()


if __name__ == "__main__":
    app.run()
