import os
import sqlite3
import uuid
import datetime

from flask import (
    Flask,
    render_template,
    request,
    redirect,
    url_for,
    send_from_directory,
    flash,
)
from werkzeug.utils import secure_filename

app = Flask(__name__)
BASE_DIR = os.path.dirname(os.path.abspath(__file__))

app.config.update(
    SECRET_KEY=os.environ.get("SECRET_KEY", "change-me-in-production"),
    UPLOAD_FOLDER=os.path.join(BASE_DIR, "uploads"),
    MAX_CONTENT_LENGTH=16 * 1024 * 1024,
    DATABASE=os.path.join(BASE_DIR, "files.db"),
    ALLOWED_EXTENSIONS={
        "txt", "pdf", "png", "jpg", "jpeg", "gif", "zip", "csv", "json",
        "mp4", "mp3", "doc", "docx", "xls", "xlsx",
    },
)


def init_app():
    os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)
    conn = sqlite3.connect(app.config["DATABASE"])
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS file_metadata (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            original_filename TEXT NOT NULL,
            stored_filename TEXT NOT NULL UNIQUE,
            file_size INTEGER NOT NULL,
            content_type TEXT,
            uploaded_at TEXT NOT NULL
        )
        """
    )
    conn.commit()
    conn.close()


init_app()


def get_file_rows():
    conn = sqlite3.connect(app.config["DATABASE"])
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        "SELECT * FROM file_metadata ORDER BY uploaded_at DESC"
    ).fetchall()
    conn.close()
    return rows


def get_file_by_id(file_id):
    conn = sqlite3.connect(app.config["DATABASE"])
    conn.row_factory = sqlite3.Row
    row = conn.execute(
        "SELECT * FROM file_metadata WHERE id = ?", (file_id,)
    ).fetchone()
    conn.close()
    return row


def get_file_by_name(name):
    conn = sqlite3.connect(app.config["DATABASE"])
    conn.row_factory = sqlite3.Row
    row = conn.execute(
        "SELECT * FROM file_metadata WHERE stored_filename = ? OR original_filename = ?",
        (name, name),
    ).fetchone()
    conn.close()
    return row


def allowed_file(filename):
    if not filename or "." not in filename:
        return False
    ext = filename.rsplit(".", 1)[1].lower()
    return ext in app.config["ALLOWED_EXTENSIONS"]


@app.errorhandler(413)
def request_entity_too_large(error):
    flash("File is too large. Maximum size is 16 MB.", "error")
    return redirect(url_for("files"))


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/files", methods=["GET"])
def files():
    return render_template("downloads.html", files=get_file_rows())


@app.route("/fileupload", methods=["GET", "POST"])
def upload():
    if request.method == "POST":
        file = request.files.get("file")
        if not file or file.filename == "":
            flash("Please choose a file to upload.", "error")
            return redirect(url_for("files"))

        if not allowed_file(file.filename):
            flash("File type is not allowed.", "error")
            return redirect(url_for("files"))

        original_filename = secure_filename(file.filename) or "unnamed"
        ext = original_filename.rsplit(".", 1)[1].lower() if "." in original_filename else ""
        stored_filename = f"{uuid.uuid4().hex}.{ext}" if ext else uuid.uuid4().hex
        file_path = os.path.join(app.config["UPLOAD_FOLDER"], stored_filename)

        try:
            file.save(file_path)
            file_size = os.path.getsize(file_path)
            content_type = file.mimetype or "application/octet-stream"
            uploaded_at = datetime.datetime.now().isoformat()

            conn = sqlite3.connect(app.config["DATABASE"])
            try:
                conn.execute(
                    """
                    INSERT INTO file_metadata (
                        original_filename,
                        stored_filename,
                        file_size,
                        content_type,
                        uploaded_at
                    ) VALUES (?, ?, ?, ?, ?)
                    """,
                    (original_filename, stored_filename, file_size, content_type, uploaded_at),
                )
                conn.commit()
            finally:
                conn.close()
        except Exception:
            if os.path.exists(file_path):
                os.remove(file_path)
            raise

        flash("File uploaded successfully.", "success")
        return redirect(url_for("files"))

    return render_template("downloads.html", files=get_file_rows())


@app.route("/download", methods=["GET"])
def download():
    file_param = request.args.get("file", "").strip()
    if not file_param:
        flash("No file specified.", "error")
        return redirect(url_for("files"))

    row = None
    if file_param.isdigit():
        row = get_file_by_id(int(file_param))
    else:
        safe_name = secure_filename(file_param)
        if safe_name:
            row = get_file_by_name(safe_name)
        if not row:
            row = get_file_by_name(file_param)

    if not row:
        flash("File not found.", "error")
        return redirect(url_for("files"))

    stored_filename = row["stored_filename"]
    original_filename = row["original_filename"]

    if not os.path.exists(os.path.join(app.config["UPLOAD_FOLDER"], stored_filename)):
        flash("File is missing from storage.", "error")
        return redirect(url_for("files"))

    return send_from_directory(
        app.config["UPLOAD_FOLDER"],
        stored_filename,
        as_attachment=True,
        download_name=original_filename,
    )


if __name__ == "__main__":
    app.run()
