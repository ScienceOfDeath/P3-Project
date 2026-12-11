import sqlite3
from contextlib import closing
from io import BytesIO
from pathlib import Path
from unicodedata import category
from uuid import uuid4

from flask import Flask, abort, redirect, render_template, request, send_file, url_for


MAX_FILE_MIB = 16
MAX_FILE_BYTES = MAX_FILE_MIB * 1024 * 1024


def create_app():
    app = Flask(__name__)
    app.config.from_mapping(
        UPLOAD_DATABASE=str(Path(app.instance_path) / "uploads.sqlite3"),
        MAX_CONTENT_LENGTH=MAX_FILE_BYTES + 64 * 1024,
    )
    app.config.from_prefixed_env()
    database = Path(app.config["UPLOAD_DATABASE"])
    database.parent.mkdir(parents=True, exist_ok=True)

    with closing(sqlite3.connect(database)) as connection, connection:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS uploads (
                id TEXT PRIMARY KEY,
                filename TEXT NOT NULL,
                contents BLOB NOT NULL
            )
            """
        )

    def portal(*, message=None, error=None, status=200):
        with closing(sqlite3.connect(database)) as connection:
            files = connection.execute(
                "SELECT id, filename, length(contents) FROM uploads ORDER BY rowid DESC"
            ).fetchall()
        return render_template(
            "downloads.html",
            files=files,
            max_file_mib=MAX_FILE_MIB,
            message=message,
            error=error,
        ), status

    @app.get("/")
    def index():
        message = "File uploaded." if request.args.get("uploaded") == "1" else None
        return portal(message=message)

    @app.post("/fileupload")
    def upload():
        uploaded_file = request.files.get("file")
        if uploaded_file is None or not uploaded_file.filename:
            return portal(error="Choose a file to upload.", status=400)

        filename = uploaded_file.filename.replace("\\", "/").rsplit("/", 1)[-1]
        filename = "".join(char for char in filename if category(char) != "Cc").strip()
        if filename in {"", ".", ".."} or len(filename) > 255:
            return portal(error="Choose a filename between 1 and 255 characters.", status=400)

        contents = uploaded_file.stream.read(MAX_FILE_BYTES + 1)
        if len(contents) > MAX_FILE_BYTES:
            abort(413)

        with closing(sqlite3.connect(database)) as connection, connection:
            connection.execute(
                "INSERT INTO uploads (id, filename, contents) VALUES (?, ?, ?)",
                (uuid4().hex, filename, contents),
            )
        return redirect(url_for("index", uploaded=1), code=303)

    @app.get("/download")
    def download():
        file_id = request.args.get("file")
        if not file_id:
            abort(400)

        with closing(sqlite3.connect(database)) as connection:
            stored_file = connection.execute(
                "SELECT filename, contents FROM uploads WHERE id = ?", (file_id,)
            ).fetchone()
        if stored_file is None:
            abort(404)

        filename, contents = stored_file
        response = send_file(
            BytesIO(contents),
            mimetype="application/octet-stream",
            as_attachment=True,
            download_name=filename,
        )
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.errorhandler(413)
    def file_too_large(_error):
        return portal(error=f"Files must be {MAX_FILE_MIB} MiB or smaller.", status=413)

    return app


app = create_app()


if __name__ == "__main__":
    app.run()
