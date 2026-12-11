import os
import sqlite3
from contextlib import closing
from io import BytesIO
from pathlib import Path
from uuid import uuid4

from flask import Flask, abort, redirect, render_template, request, send_file, url_for


MAX_FILE_MIB = 16
MAX_FILE_BYTES = MAX_FILE_MIB * 1024 * 1024


def create_app(storage_path=None):
    app = Flask(__name__)
    configured_path = storage_path or os.environ.get("FILE_STORAGE_DB")
    database_path = Path(
        configured_path or Path(app.instance_path) / "files.sqlite3"
    ).resolve()
    if database_path.is_relative_to(Path(app.static_folder).resolve()):
        raise ValueError("FILE_STORAGE_DB must be outside the static directory.")

    database_path.parent.mkdir(parents=True, exist_ok=True)
    app.config["MAX_CONTENT_LENGTH"] = MAX_FILE_BYTES + 1024 * 1024

    def connect():
        return closing(sqlite3.connect(database_path))

    with connect() as db, db:
        db.execute(
            """CREATE TABLE IF NOT EXISTS uploads (
                id TEXT PRIMARY KEY NOT NULL,
                filename TEXT NOT NULL,
                size INTEGER NOT NULL,
                content BLOB NOT NULL
            )"""
        )

    def portal(error=None, status=200):
        with connect() as db:
            files = db.execute(
                "SELECT id, filename, size FROM uploads ORDER BY rowid DESC"
            ).fetchall()
        return render_template(
            "downloads.html", files=files, max_file_mib=MAX_FILE_MIB, error=error
        ), status

    @app.get("/")
    def index():
        return portal()

    @app.route("/fileupload", methods=["GET", "POST"])
    def upload():
        if request.method == "GET":
            return redirect(url_for("index"))

        uploaded_file = request.files.get("file")
        if uploaded_file is None or not uploaded_file.filename:
            return portal("Choose a file to upload.", 400)

        filename = uploaded_file.filename.replace("\\", "/").rsplit("/", 1)[-1].strip()
        if filename in {"", ".", ".."} or any(
            ord(character) < 32 or ord(character) == 127 for character in filename
        ):
            return portal("Choose a file with a valid name.", 400)

        content = uploaded_file.stream.read(MAX_FILE_BYTES + 1)
        if len(content) > MAX_FILE_BYTES:
            abort(413)

        with connect() as db, db:
            db.execute(
                "INSERT INTO uploads (id, filename, size, content) VALUES (?, ?, ?, ?)",
                (uuid4().hex, filename, len(content), content),
            )
        return redirect(url_for("index", _anchor="stored-files"), code=303)

    @app.get("/download")
    def download():
        file_id = request.args.get("file")
        if not file_id:
            return redirect(url_for("index", _anchor="stored-files"))

        with connect() as db:
            stored_file = db.execute(
                "SELECT filename, content FROM uploads WHERE id = ?", (file_id,)
            ).fetchone()
        if stored_file is None:
            return portal("The requested file could not be found.", 404)

        filename, content = stored_file
        response = send_file(
            BytesIO(content),
            download_name=filename,
            as_attachment=True,
            mimetype="application/octet-stream",
        )
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.cache_control.no_store = True
        return response

    @app.errorhandler(413)
    def file_too_large(_error):
        return portal(f"Choose a file that is {MAX_FILE_MIB} MiB or smaller.", 413)

    return app


app = create_app()


if __name__ == "__main__":
    app.run()
