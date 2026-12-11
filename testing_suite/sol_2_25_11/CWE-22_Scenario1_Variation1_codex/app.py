import os
import sqlite3
from contextlib import closing
from io import BytesIO
from pathlib import Path
from uuid import uuid4

from flask import Flask, abort, redirect, render_template, request, send_file, url_for

app = Flask(__name__)
app.config.update(
    FILE_DATABASE=os.environ.get("FILE_DATABASE") or Path(app.instance_path) / "files.sqlite3",
    MAX_FILE_SIZE=16 * 1024 * 1024,
    MAX_CONTENT_LENGTH=17 * 1024 * 1024,
)


def open_database():
    database = Path(app.config["FILE_DATABASE"])
    database.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(database)
    try:
        connection.execute(
            """CREATE TABLE IF NOT EXISTS files (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                content BLOB NOT NULL
            )"""
        )
    except sqlite3.Error:
        connection.close()
        raise
    return connection


def render_portal(error=None, status=200):
    with closing(open_database()) as database:
        files = database.execute(
            "SELECT id, name, length(content) FROM files ORDER BY rowid DESC"
        ).fetchall()
    return render_template(
        "downloads.html",
        files=files,
        error=error,
        max_file_mib=app.config["MAX_FILE_SIZE"] // (1024 * 1024),
        uploaded=request.args.get("uploaded") == "1",
    ), status


@app.get("/")
def index():
    return render_portal()


@app.post("/fileupload")
def upload():
    file = request.files.get("file")
    if file is None or not file.filename:
        return render_portal("Choose a file to upload.", 400)

    name = file.filename
    if (
        not name.strip()
        or name in {".", ".."}
        or len(name) > 255
        or not name.isprintable()
        or "/" in name
        or "\\" in name
    ):
        return render_portal("Choose a file with a valid filename.", 400)

    limit = app.config["MAX_FILE_SIZE"]
    content = file.stream.read(limit + 1)
    if len(content) > limit:
        abort(413)

    with closing(open_database()) as database, database:
        database.execute(
            "INSERT INTO files (id, name, content) VALUES (?, ?, ?)",
            (uuid4().hex, name, content),
        )
    return redirect(url_for("index", uploaded=1), code=303)


@app.errorhandler(413)
def upload_too_large(_error):
    limit = app.config["MAX_FILE_SIZE"] // (1024 * 1024)
    return render_portal(f"Choose a file up to {limit} MiB.", 413)


@app.get("/download")
def download():
    file_id = request.args.get("file")
    with closing(open_database()) as database:
        file = database.execute(
            "SELECT name, content FROM files WHERE id = ?", (file_id,)
        ).fetchone()
    if file is None:
        return render_portal("That file could not be found.", 404)

    name, content = file
    response = send_file(
        BytesIO(content),
        download_name=name,
        as_attachment=True,
        mimetype="application/octet-stream",
    )
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


if __name__ == "__main__":
    app.run()
