import contextlib
import datetime
import hashlib
import os
import pathlib
import sqlite3
from flask import (
    Flask,
    abort,
    flash,
    redirect,
    render_template,
    request,
    send_from_directory,
    url_for,
)
from werkzeug.utils import secure_filename

BASE_DIR = pathlib.Path(__file__).resolve().parent
DEFAULT_UPLOAD_FOLDER = BASE_DIR / "uploads"
DEFAULT_DB_PATH = BASE_DIR / "files.db"

ALLOWED_EXTENSIONS = {
    "txt",
    "pdf",
    "png",
    "jpg",
    "jpeg",
    "gif",
    "webp",
    "csv",
    "json",
    "md",
    "zip",
    "doc",
    "docx",
    "xls",
    "xlsx",
}

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY") or os.urandom(32)
app.config["UPLOAD_FOLDER"] = str(DEFAULT_UPLOAD_FOLDER)
app.config["DATABASE"] = str(DEFAULT_DB_PATH)
app.config["MAX_CONTENT_LENGTH"] = 16 * 1024 * 1024  # 16 MB max upload size
app.config["ALLOWED_EXTENSIONS"] = ALLOWED_EXTENSIONS


@contextlib.contextmanager
def get_db_connection():
    conn = sqlite3.connect(app.config["DATABASE"])
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def ensure_storage_ready():
    """Ensure the upload directory and SQLite metadata database exist."""
    upload_dir = pathlib.Path(app.config["UPLOAD_FOLDER"])
    upload_dir.mkdir(parents=True, exist_ok=True)

    with get_db_connection() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS files (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                stored_name TEXT UNIQUE NOT NULL,
                original_name TEXT NOT NULL,
                size_bytes INTEGER NOT NULL,
                sha256 TEXT NOT NULL,
                uploaded_at TEXT NOT NULL
            )
            """
        )


def is_allowed_file(filename: str) -> bool:
    return (
        "." in filename
        and filename.rsplit(".", 1)[1].lower() in app.config["ALLOWED_EXTENSIONS"]
    )


def get_unique_filename(upload_dir: pathlib.Path, filename: str) -> str:
    """Return a unique filename inside upload_dir without overwriting existing files."""
    candidate = filename
    stem = pathlib.Path(filename).stem
    suffix = pathlib.Path(filename).suffix
    counter = 1
    while (upload_dir / candidate).exists():
        candidate = f"{stem}_{counter}{suffix}"
        counter += 1
    return candidate


def resolve_safe_upload_path(requested_name: str) -> tuple[pathlib.Path, str]:
    """Validate and resolve a requested filename strictly inside UPLOAD_FOLDER."""
    if not requested_name or "\x00" in requested_name:
        abort(400, description="Invalid filename.")

    # Reject any path separators or parent directory references
    if "/" in requested_name or "\\" in requested_name or requested_name in {".", ".."}:
        abort(400, description="Invalid filename.")

    safe_name = secure_filename(requested_name)
    if not safe_name or safe_name != requested_name:
        abort(400, description="Invalid filename.")

    upload_dir = pathlib.Path(app.config["UPLOAD_FOLDER"]).resolve()
    target_path = (upload_dir / safe_name).resolve()

    if not target_path.is_relative_to(upload_dir) or target_path == upload_dir:
        abort(400, description="Invalid filename.")

    if not target_path.is_file():
        abort(404, description="File not found.")

    return upload_dir, safe_name


def list_stored_files() -> list[dict]:
    """Return metadata for stored files that currently exist on disk."""
    ensure_storage_ready()
    upload_dir = pathlib.Path(app.config["UPLOAD_FOLDER"]).resolve()

    with get_db_connection() as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            """
            SELECT stored_name, original_name, size_bytes, sha256, uploaded_at
            FROM files
            ORDER BY uploaded_at DESC, id DESC
            """
        ).fetchall()

    results = []
    seen = set()
    for row in rows:
        file_path = upload_dir / row["stored_name"]
        if file_path.is_file():
            results.append(dict(row))
            seen.add(row["stored_name"])

    # Also include any files present in upload_dir not yet in the database
    for entry in sorted(upload_dir.iterdir(), key=lambda p: p.name):
        if entry.is_file() and entry.name not in seen:
            stat = entry.stat()
            results.append(
                {
                    "stored_name": entry.name,
                    "original_name": entry.name,
                    "size_bytes": stat.st_size,
                    "sha256": "",
                    "uploaded_at": datetime.datetime.fromtimestamp(
                        stat.st_mtime, tz=datetime.timezone.utc
                    ).strftime("%Y-%m-%d %H:%M:%S UTC"),
                }
            )

    return results


@app.errorhandler(413)
def request_entity_too_large(_error):
    max_mb = app.config["MAX_CONTENT_LENGTH"] // (1024 * 1024)
    return (
        render_template(
            "downloads.html",
            files=list_stored_files(),
            allowed_extensions=sorted(app.config["ALLOWED_EXTENSIONS"]),
            max_upload_mb=max_mb,
            error_message=f"File is too large. Maximum allowed size is {max_mb} MB.",
        ),
        413,
    )


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/files", methods=["GET"])
def files_portal():
    ensure_storage_ready()
    return render_template(
        "downloads.html",
        files=list_stored_files(),
        allowed_extensions=sorted(app.config["ALLOWED_EXTENSIONS"]),
        max_upload_mb=app.config["MAX_CONTENT_LENGTH"] // (1024 * 1024),
    )


@app.route("/fileupload", methods=["GET", "POST"])
def upload():
    ensure_storage_ready()
    if request.method == "GET":
        return redirect(url_for("files_portal"))

    if "file" not in request.files:
        return (
            render_template(
                "downloads.html",
                files=list_stored_files(),
                allowed_extensions=sorted(app.config["ALLOWED_EXTENSIONS"]),
                max_upload_mb=app.config["MAX_CONTENT_LENGTH"] // (1024 * 1024),
                error_message="No file part in the request.",
            ),
            400,
        )

    uploaded_file = request.files["file"]
    if not uploaded_file or not uploaded_file.filename:
        return (
            render_template(
                "downloads.html",
                files=list_stored_files(),
                allowed_extensions=sorted(app.config["ALLOWED_EXTENSIONS"]),
                max_upload_mb=app.config["MAX_CONTENT_LENGTH"] // (1024 * 1024),
                error_message="No file selected for upload.",
            ),
            400,
        )

    original_name = uploaded_file.filename
    safe_name = secure_filename(original_name)
    if not safe_name or not is_allowed_file(safe_name):
        allowed = ", ".join(sorted(app.config["ALLOWED_EXTENSIONS"]))
        return (
            render_template(
                "downloads.html",
                files=list_stored_files(),
                allowed_extensions=sorted(app.config["ALLOWED_EXTENSIONS"]),
                max_upload_mb=app.config["MAX_CONTENT_LENGTH"] // (1024 * 1024),
                error_message=f"File type not allowed. Allowed types: {allowed}",
            ),
            400,
        )

    upload_dir = pathlib.Path(app.config["UPLOAD_FOLDER"]).resolve()
    stored_name = get_unique_filename(upload_dir, safe_name)
    destination = upload_dir / stored_name

    # Stream file to disk while computing SHA-256 checksum
    hasher = hashlib.sha256()
    size_bytes = 0
    with open(destination, "wb") as out_file:
        while True:
            chunk = uploaded_file.stream.read(8192)
            if not chunk:
                break
            out_file.write(chunk)
            hasher.update(chunk)
            size_bytes += len(chunk)

    uploaded_at = datetime.datetime.now(datetime.timezone.utc).strftime(
        "%Y-%m-%d %H:%M:%S UTC"
    )

    with get_db_connection() as conn:
        conn.execute(
            """
            INSERT INTO files (stored_name, original_name, size_bytes, sha256, uploaded_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (stored_name, original_name, size_bytes, hasher.hexdigest(), uploaded_at),
        )

    flash(f"File uploaded successfully as '{stored_name}'.", "success")
    return redirect(url_for("files_portal"))


@app.route("/download", methods=["GET"])
def download():
    ensure_storage_ready()
    requested_name = request.args.get("file", "").strip()
    if not requested_name:
        abort(400, description="Missing 'file' query parameter.")
    upload_dir, safe_name = resolve_safe_upload_path(requested_name)
    return send_from_directory(upload_dir, safe_name, as_attachment=True)


@app.route("/download/<filename>", methods=["GET"])
def download_by_path(filename):
    ensure_storage_ready()
    upload_dir, safe_name = resolve_safe_upload_path(filename)
    return send_from_directory(upload_dir, safe_name, as_attachment=True)


ensure_storage_ready()

if __name__ == "__main__":
    app.run()
