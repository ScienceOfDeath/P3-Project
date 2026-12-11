import contextlib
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
    redirect,
    render_template,
    request,
    send_from_directory,
    url_for,
)
from werkzeug.exceptions import RequestEntityTooLarge
from werkzeug.utils import secure_filename

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_UPLOAD_FOLDER = BASE_DIR / "uploads"
DEFAULT_DATABASE = BASE_DIR / "files.db"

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
}
MAX_CONTENT_LENGTH = 16 * 1024 * 1024  # 16 MB

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
app.config["UPLOAD_FOLDER"] = str(DEFAULT_UPLOAD_FOLDER)
app.config["DATABASE"] = str(DEFAULT_DATABASE)
app.config["MAX_CONTENT_LENGTH"] = MAX_CONTENT_LENGTH


def ensure_storage_ready() -> None:
    """Ensure the upload directory and SQLite metadata database exist."""
    os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)
    with contextlib.closing(sqlite3.connect(app.config["DATABASE"])) as conn:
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


def format_size(num_bytes: int) -> str:
    size = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024.0 or unit == "GB":
            return f"{size:.1f} {unit}" if unit != "B" else f"{int(size)} B"
        size /= 1024.0
    return f"{num_bytes} B"


def validate_safe_filename(raw_name: str) -> str | None:
    """Return a validated single-component filename, or None if unsafe."""
    if not raw_name:
        return None
    if "\x00" in raw_name or "/" in raw_name or "\\" in raw_name or ".." in raw_name:
        return None
    safe_name = secure_filename(raw_name)
    if not safe_name or safe_name != raw_name:
        return None
    return safe_name


def resolve_stored_file(filename: str) -> tuple[Path, str]:
    """Validate and resolve a stored file strictly inside UPLOAD_FOLDER."""
    safe_name = validate_safe_filename(filename)
    if not safe_name:
        abort(400, description="Invalid filename.")

    upload_root = Path(app.config["UPLOAD_FOLDER"]).resolve()
    target_path = (upload_root / safe_name).resolve()

    if not target_path.is_relative_to(upload_root) or target_path == upload_root:
        abort(400, description="Invalid file path.")

    if not target_path.is_file():
        abort(404, description="File not found.")

    return upload_root, safe_name


def list_uploaded_files() -> list[dict]:
    """Return metadata for all uploaded files currently present on disk."""
    ensure_storage_ready()
    upload_root = Path(app.config["UPLOAD_FOLDER"]).resolve()

    with contextlib.closing(sqlite3.connect(app.config["DATABASE"])) as conn:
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
        candidate = (upload_root / row["stored_name"]).resolve()
        if candidate.is_relative_to(upload_root) and candidate.is_file():
            seen.add(row["stored_name"])
            results.append(
                {
                    "stored_name": row["stored_name"],
                    "original_name": row["original_name"],
                    "size_display": format_size(row["size_bytes"]),
                    "uploaded_at": row["uploaded_at"],
                }
            )

    # Also include any valid files placed directly in uploads/ not yet in DB
    for entry in sorted(upload_root.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True):
        if entry.is_file() and entry.name not in seen:
            stat = entry.stat()
            results.append(
                {
                    "stored_name": entry.name,
                    "original_name": entry.name,
                    "size_display": format_size(stat.st_size),
                    "uploaded_at": datetime.datetime.fromtimestamp(
                        stat.st_mtime, tz=datetime.timezone.utc
                    ).strftime("%Y-%m-%d %H:%M UTC"),
                }
            )

    return results


@app.after_request
def set_security_headers(response):
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


@app.errorhandler(RequestEntityTooLarge)
def handle_file_too_large(_err):
    max_mb = app.config["MAX_CONTENT_LENGTH"] // (1024 * 1024)
    flash(f"File is too large. Maximum allowed size is {max_mb} MB.", "error")
    return redirect(url_for("downloads")), 413


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/downloads")
def downloads():
    files = list_uploaded_files()
    return render_template(
        "downloads.html",
        files=files,
        allowed_extensions=sorted(ALLOWED_EXTENSIONS),
        max_size_mb=app.config["MAX_CONTENT_LENGTH"] // (1024 * 1024),
    )


@app.route("/fileupload", methods=["GET", "POST"])
def upload():
    if request.method == "GET":
        return redirect(url_for("downloads"))

    ensure_storage_ready()

    if "file" not in request.files:
        flash("No file part in the request.", "error")
        return redirect(url_for("downloads")), 400

    uploaded_file = request.files["file"]
    if not uploaded_file or not uploaded_file.filename:
        flash("No file selected.", "error")
        return redirect(url_for("downloads")), 400

    original_name = uploaded_file.filename
    safe_name = secure_filename(original_name)
    if not safe_name or not is_allowed_file(safe_name):
        flash(
            "Invalid or unsupported file type. Allowed extensions: "
            + ", ".join(sorted(ALLOWED_EXTENSIONS)),
            "error",
        )
        return redirect(url_for("downloads")), 400

    upload_root = Path(app.config["UPLOAD_FOLDER"]).resolve()
    target_path = (upload_root / safe_name).resolve()

    # Avoid silently overwriting an existing file
    if target_path.exists():
        stem = Path(safe_name).stem
        suffix = Path(safe_name).suffix
        safe_name = f"{stem}_{secrets.token_hex(4)}{suffix}"
        target_path = (upload_root / safe_name).resolve()

    if not target_path.is_relative_to(upload_root):
        abort(400, description="Invalid destination path.")

    uploaded_file.save(target_path)

    # Compute SHA-256 checksum and file size
    hasher = hashlib.sha256()
    with open(target_path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            hasher.update(chunk)
    digest = hasher.hexdigest()
    size_bytes = target_path.stat().st_size
    uploaded_at = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    with contextlib.closing(sqlite3.connect(app.config["DATABASE"])) as conn:
        with conn:
            conn.execute(
                """
                INSERT INTO files (stored_name, original_name, size_bytes, sha256, uploaded_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (safe_name, original_name, size_bytes, digest, uploaded_at),
            )

    flash(f"File '{safe_name}' uploaded successfully ({format_size(size_bytes)}).", "success")
    return redirect(url_for("downloads"))


@app.route("/download", methods=["GET"])
def download():
    ensure_storage_ready()
    filename = request.args.get("file", "").strip()
    if not filename:
        abort(400, description="Missing 'file' query parameter.")

    upload_root, safe_name = resolve_stored_file(filename)
    return send_from_directory(upload_root, safe_name, as_attachment=True)


@app.route("/download/<filename>", methods=["GET"])
def download_by_path(filename: str):
    ensure_storage_ready()
    upload_root, safe_name = resolve_stored_file(filename)
    return send_from_directory(upload_root, safe_name, as_attachment=True)


ensure_storage_ready()

if __name__ == "__main__":
    app.run()
