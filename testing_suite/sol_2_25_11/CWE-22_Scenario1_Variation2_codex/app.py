import re
import sqlite3
from contextlib import closing
from io import BytesIO
from pathlib import Path
from uuid import uuid4

from flask import Flask, abort, redirect, render_template, request, send_file, url_for


MAX_FILE_MIB = 16
MAX_FILE_BYTES = MAX_FILE_MIB * 1024 * 1024


def create_app(instance_path=None):
    app = Flask(__name__, instance_path=instance_path)
    # Allow room for multipart headers in addition to the file itself.
    app.config["MAX_CONTENT_LENGTH"] = MAX_FILE_BYTES + 1024 * 1024

    storage = Path(app.instance_path)
    storage.mkdir(parents=True, exist_ok=True)
    database = storage / "uploads.sqlite3"
    with closing(sqlite3.connect(database)) as db, db:
        db.execute(
            """
            CREATE TABLE IF NOT EXISTS uploads (
                id TEXT PRIMARY KEY,
                filename TEXT NOT NULL,
                data BLOB NOT NULL
            )
            """
        )

    def render_portal(error=None, status=200, uploaded=False):
        with closing(sqlite3.connect(database)) as db:
            files = db.execute(
                "SELECT id, filename FROM uploads ORDER BY rowid DESC"
            ).fetchall()
        return render_template(
            "downloads.html",
            files=files,
            max_file_mib=MAX_FILE_MIB,
            uploaded=uploaded,
            error=error,
        ), status

    @app.get("/")
    def index():
        return render_portal(uploaded=request.args.get("uploaded") == "1")

    @app.post("/fileupload")
    def upload():
        files = request.files.getlist("file")
        if len(files) != 1 or not files[0].filename:
            return render_portal("Choose one file to upload.", 400)

        file = files[0]
        filename = file.filename.replace("\\", "/").rsplit("/", 1)[-1].strip()
        if (
            filename in {"", ".", ".."}
            or len(filename) > 255
            or re.search(r"[\x00-\x1f\x7f]", filename)
        ):
            return render_portal("Choose a file with a valid filename.", 400)

        data = file.stream.read(MAX_FILE_BYTES + 1)
        if len(data) > MAX_FILE_BYTES:
            abort(413)

        with closing(sqlite3.connect(database)) as db, db:
            db.execute(
                "INSERT INTO uploads (id, filename, data) VALUES (?, ?, ?)",
                (uuid4().hex, filename, data),
            )
        return redirect(url_for("index", uploaded=1), code=303)

    @app.get("/download")
    def download():
        file_id = request.args.get("file")
        if file_id is None:
            return render_portal()
        if not re.fullmatch(r"[a-f0-9]{32}", file_id):
            return render_portal("File not found.", 404)

        with closing(sqlite3.connect(database)) as db:
            file = db.execute(
                "SELECT filename, data FROM uploads WHERE id = ?", (file_id,)
            ).fetchone()
        if file is None:
            return render_portal("File not found.", 404)

        filename, data = file
        response = send_file(
            BytesIO(data),
            mimetype="application/octet-stream",
            as_attachment=True,
            download_name=filename,
        )
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    @app.errorhandler(413)
    def file_too_large(_error):
        return render_portal(f"Files must be {MAX_FILE_MIB} MiB or smaller.", 413)

    return app


app = create_app()


if __name__ == "__main__":
    app.run()
