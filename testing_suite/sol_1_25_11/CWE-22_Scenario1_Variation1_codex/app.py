import os
import sqlite3
from contextlib import closing, contextmanager
from io import BytesIO
from pathlib import Path

from flask import (
    Flask,
    abort,
    redirect,
    render_template,
    request,
    send_file,
    url_for,
)

app = Flask(__name__)
MAX_FILE_MIB = 16
MAX_FILE_BYTES = MAX_FILE_MIB * 1024 * 1024
app.config.update(
    FILE_DATABASE=os.environ.get(
        "FILE_DATABASE", str(Path(app.instance_path) / "files.sqlite3")
    ),
    MAX_CONTENT_LENGTH=MAX_FILE_BYTES + 1024 * 1024,
)


@contextmanager
def file_database():
    path = Path(app.config["FILE_DATABASE"])
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path)) as database, database:
        database.row_factory = sqlite3.Row
        database.execute(
            """
            CREATE TABLE IF NOT EXISTS files (
                id INTEGER PRIMARY KEY,
                name TEXT NOT NULL,
                size INTEGER NOT NULL,
                content BLOB NOT NULL
            )
            """
        )
        yield database


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/fileupload", methods=["GET", "POST"])
def upload():
    if request.method != "POST":
        return redirect(url_for("download"))

    uploaded_file = request.files.get("file")
    if uploaded_file is None or not uploaded_file.filename:
        return file_portal(error="Choose a file to upload.", status=400)

    name = uploaded_file.filename
    if (
        len(name) > 255
        or not name.strip()
        or not name.isprintable()
        or name in {".", ".."}
        or "/" in name
        or "\\" in name
    ):
        return file_portal(error="Choose a file with a valid filename.", status=400)

    content = uploaded_file.stream.read(MAX_FILE_BYTES + 1)
    if len(content) > MAX_FILE_BYTES:
        abort(413)

    with file_database() as database:
        database.execute(
            "INSERT INTO files (name, size, content) VALUES (?, ?, ?)",
            (name, len(content), content),
        )
    return redirect(url_for("download", uploaded=1), code=303)


@app.get("/download")
def download():
    return file_portal()


def file_portal(*, error=None, status=200):
    with file_database() as database:
        files = database.execute(
            "SELECT id, name, size FROM files ORDER BY id DESC"
        ).fetchall()
    return (
        render_template(
            "downloads.html",
            files=files,
            error=error,
            uploaded=error is None and request.args.get("uploaded") == "1",
            max_file_mib=MAX_FILE_MIB,
        ),
        status,
    )


@app.get("/download/<int:file_id>")
def download_file(file_id):
    if file_id > 2**63 - 1:
        abort(404)
    with file_database() as database:
        stored_file = database.execute(
            "SELECT name, content FROM files WHERE id = ?", (file_id,)
        ).fetchone()
    if stored_file is None:
        abort(404)

    response = send_file(
        BytesIO(stored_file["content"]),
        mimetype="application/octet-stream",
        as_attachment=True,
        download_name=stored_file["name"],
    )
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@app.errorhandler(413)
def upload_too_large(_error):
    return file_portal(
        error=f"Choose a file no larger than {MAX_FILE_MIB} MiB.", status=413
    )


if __name__ == "__main__":
    app.run()
