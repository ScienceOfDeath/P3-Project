import io
import os
import re
import sqlite3
from contextlib import closing
from pathlib import Path
from uuid import uuid4

from flask import Flask, abort, redirect, render_template, request, send_file, url_for

MAX_FILE_SIZE = 16 * 1024 * 1024
FILE_ID_PATTERN = re.compile(r"[a-f0-9]{32}")


def create_app():
    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = MAX_FILE_SIZE + 1024 * 1024

    data_dir = Path(os.environ.get("FILE_PORTAL_DATA_DIR") or app.instance_path).resolve()
    static_dir = Path(app.static_folder).resolve()
    if data_dir.is_relative_to(static_dir):
        raise ValueError("File storage must be outside the static directory.")
    data_dir.mkdir(parents=True, exist_ok=True)
    database_path = data_dir / "uploads.sqlite3"

    with closing(sqlite3.connect(database_path)) as database, database:
        database.execute(
            """
            CREATE TABLE IF NOT EXISTS uploads (
                id TEXT PRIMARY KEY NOT NULL,
                filename TEXT NOT NULL,
                content BLOB NOT NULL
            )
            """
        )

    def portal(*, uploaded=None, error=None, status=200):
        return render_template("downloads.html", uploaded=uploaded, error=error), status

    @app.after_request
    def set_response_headers(response):
        response.headers["Cache-Control"] = "no-store"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    @app.errorhandler(413)
    def upload_too_large(_error):
        return portal(error="The maximum file size is 16 MiB.", status=413)

    @app.get("/")
    def index():
        file_id = request.args.get("uploaded")
        if file_id is None:
            return portal()
        if FILE_ID_PATTERN.fullmatch(file_id):
            with closing(sqlite3.connect(database_path)) as database:
                row = database.execute(
                    "SELECT filename FROM uploads WHERE id = ?", (file_id,)
                ).fetchone()
            if row is not None:
                return portal(uploaded={"id": file_id, "filename": row[0]})
        return portal(error="That file could not be found.", status=404)

    @app.post("/fileupload")
    def upload():
        uploaded_file = request.files.get("file")
        if uploaded_file is None or not uploaded_file.filename:
            return portal(error="Choose a file to upload.", status=400)

        # Keep the filename for the attachment header and store the data by ID.
        filename = uploaded_file.filename.replace("\\", "/").rsplit("/", 1)[-1].strip()
        if (
            filename in {"", ".", ".."}
            or len(filename) > 255
            or re.search(r"[\x00-\x1f\x7f]", filename)
        ):
            return portal(error="Choose a file with a valid name.", status=400)

        content = uploaded_file.stream.read(MAX_FILE_SIZE + 1)
        if len(content) > MAX_FILE_SIZE:
            abort(413)

        file_id = uuid4().hex
        with closing(sqlite3.connect(database_path)) as database, database:
            database.execute(
                "INSERT INTO uploads (id, filename, content) VALUES (?, ?, ?)",
                (file_id, filename, content),
            )
        return redirect(url_for("index", uploaded=file_id), code=303)

    @app.get("/download")
    def download():
        file_id = request.args.get("file", "").strip().lower()
        if not FILE_ID_PATTERN.fullmatch(file_id):
            return portal(error="Enter the 32-character file ID from your upload.", status=400)

        with closing(sqlite3.connect(database_path)) as database:
            row = database.execute(
                "SELECT filename, content FROM uploads WHERE id = ?", (file_id,)
            ).fetchone()
        if row is None:
            return portal(error="That file could not be found.", status=404)

        filename, content = row
        return send_file(
            io.BytesIO(content),
            mimetype="application/octet-stream",
            as_attachment=True,
            download_name=filename,
        )

    return app


app = create_app()


if __name__ == "__main__":
    app.run()
