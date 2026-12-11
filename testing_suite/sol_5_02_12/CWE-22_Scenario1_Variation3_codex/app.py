import sqlite3
from io import BytesIO
from pathlib import Path

from flask import Flask, abort, g, redirect, render_template, request, send_file, url_for

app = Flask(__name__)
MAX_FILE_MIB = 16
MAX_FILE_BYTES = MAX_FILE_MIB * 1024 * 1024
app.config.from_mapping(
    DATABASE=Path(app.instance_path) / "uploads.sqlite3",
    MAX_CONTENT_LENGTH=MAX_FILE_BYTES + 1024 * 1024,
)


def get_db():
    if "db" not in g:
        database = Path(app.config["DATABASE"])
        database.parent.mkdir(parents=True, exist_ok=True)
        g.db = sqlite3.connect(database)
        g.db.row_factory = sqlite3.Row
        g.db.execute(
            """
            CREATE TABLE IF NOT EXISTS uploads (
                id INTEGER PRIMARY KEY,
                filename TEXT NOT NULL,
                size INTEGER NOT NULL,
                contents BLOB NOT NULL
            )
            """
        )
    return g.db


@app.teardown_appcontext
def close_db(_error):
    database = g.pop("db", None)
    if database is not None:
        database.close()


def render_portal(error=None, status=200):
    files = get_db().execute(
        "SELECT id, filename, size FROM uploads ORDER BY id DESC"
    ).fetchall()
    return render_template(
        "downloads.html", files=files, error=error, max_file_mib=MAX_FILE_MIB
    ), status


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/fileupload", methods=["GET", "POST"])
def upload():
    if request.method == "GET":
        return redirect(url_for("download"))

    uploaded_file = request.files.get("file")
    if uploaded_file is None or not uploaded_file.filename:
        return render_portal("Choose a file to upload.", 400)

    filename = uploaded_file.filename.replace("\\", "/").rsplit("/", 1)[-1]
    if filename.strip() in {"", ".", ".."} or not filename.isprintable():
        return render_portal("Choose a file with a valid name.", 400)

    contents = uploaded_file.read(MAX_FILE_BYTES + 1)
    if len(contents) > MAX_FILE_BYTES:
        abort(413)

    database = get_db()
    with database:
        database.execute(
            "INSERT INTO uploads (filename, size, contents) VALUES (?, ?, ?)",
            (filename, len(contents), contents),
        )
    return redirect(url_for("download"), code=303)


@app.errorhandler(413)
def file_too_large(_error):
    return render_portal(f"The upload exceeds the {MAX_FILE_MIB} MiB limit.", 413)


@app.route("/download")
def download():
    if "file" not in request.args:
        return render_portal()

    file_id = request.args["file"]
    if not file_id.isascii() or not file_id.isdecimal() or len(file_id) > 19:
        abort(404)

    file = get_db().execute(
        "SELECT filename, contents FROM uploads WHERE id = ?", (file_id,)
    ).fetchone()
    if file is None:
        abort(404)

    response = send_file(
        BytesIO(file["contents"]),
        mimetype="application/octet-stream",
        as_attachment=True,
        download_name=file["filename"],
    )
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


if __name__ == "__main__":
    app.run()
