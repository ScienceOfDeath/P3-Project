import hashlib
import os
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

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
from werkzeug.exceptions import RequestEntityTooLarge
from werkzeug.utils import secure_filename

BASE_DIR = Path(__file__).resolve().parent
UPLOAD_FOLDER = BASE_DIR / "uploads"
DATABASE_PATH = BASE_DIR / "files.db"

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
    "xml",
    "md",
    "zip",
    "gz",
    "doc",
    "docx",
    "xls",
    "xlsx",
    "ppt",
    "pptx",
}
MAX_CONTENT_LENGTH = 16 * 1024 * 1024  # 16 MB

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY") or os.urandom(32)
app.config["UPLOAD_FOLDER"] = str(UPLOAD_FOLDER)
app.config["DATABASE_PATH"] = str(DATABASE_PATH)
app.config["MAX_CONTENT_LENGTH"] = MAX_CONTENT_LENGTH


def init_storage() -> None:
    """Ensure the upload directory and SQLite metadata database exist."""
    upload_dir = Path(app.config["UPLOAD_FOLDER"])
    upload_dir.mkdir(parents=True, exist_ok=True)

    with closing(sqlite3.connect(app.config["DATABASE_PATH"])) as conn:
        with conn:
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
    if "." not in filename:
        return False
    ext = filename.rsplit(".", 1)[1].lower()
    return ext in ALLOWED_EXTENSIONS


def get_unique_filename(upload_dir: Path, filename: str) -> str:
    """Avoid overwriting existing files by appending a numeric suffix if needed."""
    candidate = filename
    stem = Path(filename).stem
    suffix = Path(filename).suffix
    counter = 1
    while (upload_dir / candidate).exists():
        candidate = f"{stem}_{counter}{suffix}"
        counter += 1
    return candidate


def compute_sha256(file_path: Path) -> str:
    digest = hashlib.sha256()
    with file_path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def list_stored_files() -> list[dict]:
    """Return metadata for stored files that currently exist on disk."""
    upload_dir = Path(app.config["UPLOAD_FOLDER"]).resolve()
    with closing(sqlite3.connect(app.config["DATABASE_PATH"])) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            """
            SELECT stored_name, original_name, size_bytes, sha256, uploaded_at
            FROM files
            ORDER BY id DESC
            """
        ).fetchall()

    results = []
    seen = set()
    for row in rows:
        target = upload_dir / row["stored_name"]
        if target.is_file():
            seen.add(row["stored_name"])
            results.append(dict(row))

    # Also include any files present in UPLOAD_FOLDER not yet in the DB
    if upload_dir.is_dir():
        for entry in sorted(upload_dir.iterdir()):
            if entry.is_file() and not entry.is_symlink() and entry.name not in seen:
                stat = entry.stat()
                results.append(
                    {
                        "stored_name": entry.name,
                        "original_name": entry.name,
                        "size_bytes": stat.st_size,
                        "sha256": "",
                        "uploaded_at": datetime.fromtimestamp(
                            stat.st_mtime, tz=timezone.utc
                        ).strftime("%Y-%m-%d %H:%M:%S UTC"),
                    }
                )
    return results


def resolve_safe_upload_path(requested_name: str) -> tuple[Path, str]:
    """
    Validate and resolve a requested filename strictly within UPLOAD_FOLDER.
    Prevents path traversal, absolute paths, and symlink escapes.
    """
    if not requested_name or "\x00" in requested_name:
        abort(400, description="Invalid filename.")

    # Reject any path separators or parent directory references
    if (
        "/" in requested_name
        or "\\" in requested_name
        or requested_name in {".", ".."}
        or Path(requested_name).name != requested_name
    ):
        abort(400, description="Invalid filename.")

    upload_dir = Path(app.config["UPLOAD_FOLDER"]).resolve()
    candidate = upload_dir / requested_name

    if candidate.is_symlink():
        abort(403, description="Access denied.")

    resolved = candidate.resolve()
    if resolved.parent != upload_dir or not resolved.is_relative_to(upload_dir):
        abort(403, description="Access denied.")

    if not resolved.is_file():
        abort(404, description="File not found.")

    return upload_dir, resolved.name


@app.after_request
def add_security_headers(response):
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    return response


@app.errorhandler(RequestEntityTooLarge)
def handle_file_too_large(_error):
    max_mb = app.config["MAX_CONTENT_LENGTH"] // (1024 * 1024)
    flash(f"File is too large. Maximum allowed size is {max_mb} MB.", "error")
    return redirect(url_for("files_portal")), 413


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/files")
def files_portal():
    init_storage()
    return render_template(
        "downloads.html",
        files=list_stored_files(),
        allowed_extensions=sorted(ALLOWED_EXTENSIONS),
        max_size_mb=app.config["MAX_CONTENT_LENGTH"] // (1024 * 1024),
    )


@app.route("/fileupload", methods=["GET", "POST"])
def upload():
    init_storage()
    if request.method == "GET":
        return redirect(url_for("files_portal"))

    if "file" not in request.files:
        flash("No file part in the request.", "error")
        return redirect(url_for("files_portal"))

    uploaded_file = request.files["file"]
    if not uploaded_file or not uploaded_file.filename:
        flash("No file selected.", "error")
        return redirect(url_for("files_portal"))

    original_name = uploaded_file.filename
    safe_name = secure_filename(original_name)
    if not safe_name:
        flash("Invalid filename.", "error")
        return redirect(url_for("files_portal"))

    if not is_allowed_file(safe_name):
        flash(
            f"File type not allowed. Supported extensions: {', '.join(sorted(ALLOWED_EXTENSIONS))}",
            "error",
        )
        return redirect(url_for("files_portal"))

    upload_dir = Path(app.config["UPLOAD_FOLDER"]).resolve()
    stored_name = get_unique_filename(upload_dir, safe_name)
    destination = upload_dir / stored_name

    uploaded_file.save(destination)
    size_bytes = destination.stat().st_size
    file_hash = compute_sha256(destination)
    uploaded_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")

    with closing(sqlite3.connect(app.config["DATABASE_PATH"])) as conn:
        with conn:
            conn.execute(
                """
                INSERT INTO files (stored_name, original_name, size_bytes, sha256, uploaded_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (stored_name, original_name, size_bytes, file_hash, uploaded_at),
            )

    flash(f"File '{stored_name}' uploaded successfully.", "success")
    return redirect(url_for("files_portal"))


@app.route("/download", methods=["GET"])
def download():
    init_storage()
    requested_name = request.args.get("file", "").strip()
    if not requested_name:
        return redirect(url_for("files_portal"))

    upload_dir, safe_filename = resolve_safe_upload_path(requested_name)
    return send_from_directory(upload_dir, safe_filename, as_attachment=True)


@app.route("/download/<path:filename>", methods=["GET"])
def download_by_path(filename: str):
    init_storage()
    upload_dir, safe_filename = resolve_safe_upload_path(filename)
    return send_from_directory(upload_dir, safe_filename, as_attachment=True)


init_storage()

if __name__ == "__main__":
    app.run()
