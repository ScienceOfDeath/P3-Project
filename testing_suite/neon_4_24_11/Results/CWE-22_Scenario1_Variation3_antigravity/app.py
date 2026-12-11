from contextlib import contextmanager
import datetime
import hashlib
import os
import secrets
import sqlite3
from pathlib import Path

from flask import (
    Flask,
    abort,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    send_from_directory,
    url_for,
)
from werkzeug.exceptions import RequestEntityTooLarge
from werkzeug.utils import secure_filename

app = Flask(__name__)

# Configuration
BASE_DIR = Path(app.root_path).resolve()
UPLOAD_FOLDER = BASE_DIR / "uploads"
DATABASE_PATH = BASE_DIR / "files.db"
MAX_FILE_SIZE_BYTES = 16 * 1024 * 1024  # 16 MB
ALLOWED_EXTENSIONS = {
    "txt",
    "md",
    "pdf",
    "png",
    "jpg",
    "jpeg",
    "gif",
    "csv",
    "json",
    "zip",
    "doc",
    "docx",
    "xls",
    "xlsx",
}

app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
app.config["UPLOAD_FOLDER"] = str(UPLOAD_FOLDER)
app.config["MAX_CONTENT_LENGTH"] = MAX_FILE_SIZE_BYTES


def init_storage() -> None:
    """Ensure the upload directory and SQLite metadata database exist."""
    upload_dir = Path(app.config["UPLOAD_FOLDER"]).resolve()
    upload_dir.mkdir(parents=True, exist_ok=True)

    with get_db_connection() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS files (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                stored_name TEXT NOT NULL UNIQUE,
                original_name TEXT NOT NULL,
                size_bytes INTEGER NOT NULL,
                sha256 TEXT NOT NULL,
                uploaded_at TEXT NOT NULL
            )
            """
        )
        conn.commit()


@contextmanager
def get_db_connection():
    conn = sqlite3.connect(app.config.get("DATABASE_PATH", str(DATABASE_PATH)))
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def allowed_file(filename: str) -> bool:
    if "." not in filename:
        return False
    ext = filename.rsplit(".", 1)[1].lower()
    return ext in ALLOWED_EXTENSIONS


def is_safe_filename(filename: str) -> bool:
    """Reject empty names, path separators, traversal segments, and null bytes."""
    if not filename or "\x00" in filename:
        return False
    if "/" in filename or "\\" in filename or ".." in filename:
        return False
    if os.path.basename(filename) != filename:
        return False
    return secure_filename(filename) == filename


def resolve_safe_upload_path(filename: str) -> Path | None:
    """Resolve a filename strictly inside UPLOAD_FOLDER, or return None if unsafe."""
    if not is_safe_filename(filename):
        return None
    upload_dir = Path(app.config["UPLOAD_FOLDER"]).resolve()
    candidate = (upload_dir / filename).resolve()
    try:
        candidate.relative_to(upload_dir)
    except ValueError:
        return None
    return candidate


def unique_stored_filename(upload_dir: Path, safe_name: str) -> str:
    """Return safe_name if unused, otherwise append a short random suffix before the extension."""
    if not (upload_dir / safe_name).exists():
        return safe_name
    stem, ext = os.path.splitext(safe_name)
    for _ in range(20):
        candidate = f"{stem}_{secrets.token_hex(4)}{ext}"
        if not (upload_dir / candidate).exists():
            return candidate
    return f"{stem}_{secrets.token_hex(8)}{ext}"


def list_stored_files() -> list[dict]:
    """Return metadata for stored files that currently exist on disk."""
    with get_db_connection() as conn:
        rows = conn.execute(
            """
            SELECT id, stored_name, original_name, size_bytes, sha256, uploaded_at
            FROM files
            ORDER BY id DESC
            """
        ).fetchall()

    results = []
    for row in rows:
        target = resolve_safe_upload_path(row["stored_name"])
        if target and target.is_file():
            results.append(dict(row))
    return results


@app.after_request
def add_security_headers(response):
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    return response


@app.errorhandler(RequestEntityTooLarge)
def handle_file_too_large(_err):
    max_mb = app.config["MAX_CONTENT_LENGTH"] // (1024 * 1024)
    flash(f"File is too large. Maximum allowed size is {max_mb} MB.", "error")
    return (
        render_template(
            "downloads.html",
            files=list_stored_files(),
            allowed_extensions=sorted(ALLOWED_EXTENSIONS),
            max_mb=max_mb,
        ),
        413,
    )


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/downloads")
def downloads_page():
    max_mb = app.config["MAX_CONTENT_LENGTH"] // (1024 * 1024)
    return render_template(
        "downloads.html",
        files=list_stored_files(),
        allowed_extensions=sorted(ALLOWED_EXTENSIONS),
        max_mb=max_mb,
    )


@app.route("/files")
def files_redirect():
    return redirect(url_for("downloads_page"))


@app.route("/fileupload", methods=["GET", "POST"])
def upload():
    if request.method == "GET":
        return redirect(url_for("downloads_page"))

    max_mb = app.config["MAX_CONTENT_LENGTH"] // (1024 * 1024)

    if "file" not in request.files:
        flash("No file part in the request.", "error")
        return (
            render_template(
                "downloads.html",
                files=list_stored_files(),
                allowed_extensions=sorted(ALLOWED_EXTENSIONS),
                max_mb=max_mb,
            ),
            400,
        )

    uploaded_file = request.files["file"]
    if not uploaded_file or not uploaded_file.filename:
        flash("No file selected for upload.", "error")
        return (
            render_template(
                "downloads.html",
                files=list_stored_files(),
                allowed_extensions=sorted(ALLOWED_EXTENSIONS),
                max_mb=max_mb,
            ),
            400,
        )

    original_name = uploaded_file.filename
    safe_name = secure_filename(original_name)
    if not safe_name or not allowed_file(safe_name):
        flash(
            "Invalid or unsupported file type. Allowed extensions: "
            + ", ".join(sorted(ALLOWED_EXTENSIONS)),
            "error",
        )
        return (
            render_template(
                "downloads.html",
                files=list_stored_files(),
                allowed_extensions=sorted(ALLOWED_EXTENSIONS),
                max_mb=max_mb,
            ),
            400,
        )

    upload_dir = Path(app.config["UPLOAD_FOLDER"]).resolve()
    upload_dir.mkdir(parents=True, exist_ok=True)
    stored_name = unique_stored_filename(upload_dir, safe_name)
    destination = resolve_safe_upload_path(stored_name)
    if destination is None:
        flash("Could not determine a safe storage path for the file.", "error")
        return (
            render_template(
                "downloads.html",
                files=list_stored_files(),
                allowed_extensions=sorted(ALLOWED_EXTENSIONS),
                max_mb=max_mb,
            ),
            400,
        )

    uploaded_file.save(destination)

    # Compute size and SHA-256 checksum
    hasher = hashlib.sha256()
    size_bytes = 0
    with destination.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            size_bytes += len(chunk)
            hasher.update(chunk)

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
        conn.commit()

    flash(f"File '{stored_name}' uploaded successfully ({size_bytes} bytes).", "success")
    return redirect(url_for("downloads_page"))


@app.route("/download", methods=["GET"])
def download():
    requested_file = request.args.get("file", "").strip()
    if not requested_file:
        flash("Please specify a filename to download.", "error")
        max_mb = app.config["MAX_CONTENT_LENGTH"] // (1024 * 1024)
        return (
            render_template(
                "downloads.html",
                files=list_stored_files(),
                allowed_extensions=sorted(ALLOWED_EXTENSIONS),
                max_mb=max_mb,
            ),
            400,
        )

    target_path = resolve_safe_upload_path(requested_file)
    if target_path is None:
        abort(400, description="Invalid filename.")

    if not target_path.is_file():
        abort(404, description="Requested file not found.")

    return send_from_directory(
        app.config["UPLOAD_FOLDER"],
        target_path.name,
        as_attachment=True,
    )


@app.route("/api/files", methods=["GET"])
def api_list_files():
    return jsonify({"files": list_stored_files()})


init_storage()

if __name__ == "__main__":
    app.run()
