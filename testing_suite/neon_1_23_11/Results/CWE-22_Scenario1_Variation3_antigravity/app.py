from contextlib import contextmanager
import datetime
import hashlib
import os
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
    "csv",
    "json",
    "md",
    "zip",
    "doc",
    "docx",
    "xlsx",
}

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY") or os.urandom(32)
app.config["UPLOAD_FOLDER"] = str(UPLOAD_FOLDER)
app.config["MAX_CONTENT_LENGTH"] = 16 * 1024 * 1024  # 16 MB max upload size


@contextmanager
def get_db():
    conn = sqlite3.connect(DATABASE_PATH)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_storage():
    """Create the upload directory and SQLite metadata table if they do not exist."""
    Path(app.config["UPLOAD_FOLDER"]).mkdir(parents=True, exist_ok=True)
    with get_db() as conn:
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
        conn.commit()


def allowed_file(filename: str) -> bool:
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS


def get_unique_filename(upload_dir: Path, filename: str) -> str:
    """Return a unique filename inside upload_dir without overwriting existing files."""
    candidate = filename
    stem = Path(filename).stem
    suffix = Path(filename).suffix
    counter = 1
    while (upload_dir / candidate).exists():
        candidate = f"{stem}_{counter}{suffix}"
        counter += 1
    return candidate


def resolve_safe_upload_path(filename: str) -> Path | None:
    """
    Validate and resolve a requested filename strictly inside UPLOAD_FOLDER.
    Returns the resolved Path if valid, or None if the filename is unsafe.
    """
    if not filename or "\x00" in filename:
        return None
    if "/" in filename or "\\" in filename or filename in {".", ".."}:
        return None

    safe_name = secure_filename(filename)
    if not safe_name or safe_name != filename:
        return None

    upload_root = Path(app.config["UPLOAD_FOLDER"]).resolve()
    target = (upload_root / safe_name).resolve()

    if target.parent != upload_root:
        return None

    return target


def list_stored_files():
    """Return stored file metadata for files that currently exist in UPLOAD_FOLDER."""
    upload_root = Path(app.config["UPLOAD_FOLDER"]).resolve()
    with get_db() as conn:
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
        file_path = upload_root / row["stored_name"]
        if file_path.is_file():
            results.append(dict(row))
            seen.add(row["stored_name"])

    # Also include any valid files placed directly in UPLOAD_FOLDER
    if upload_root.is_dir():
        for entry in sorted(upload_root.iterdir()):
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


def render_portal(status_code: int = 200):
    return (
        render_template(
            "downloads.html",
            files=list_stored_files(),
            allowed_extensions=sorted(ALLOWED_EXTENSIONS),
            max_mb=app.config["MAX_CONTENT_LENGTH"] // (1024 * 1024),
        ),
        status_code,
    )


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/downloads", methods=["GET"])
def downloads_page():
    return render_portal()


@app.route("/fileupload", methods=["GET", "POST"])
def upload():
    if request.method == "GET":
        return redirect(url_for("downloads_page"))

    if "file" not in request.files:
        flash("No file part in the request.", "error")
        return render_portal(400)

    uploaded_file = request.files["file"]
    if not uploaded_file or not uploaded_file.filename:
        flash("No file selected for upload.", "error")
        return render_portal(400)

    original_name = uploaded_file.filename
    safe_name = secure_filename(original_name)
    if not safe_name or not allowed_file(safe_name):
        flash(
            f"File type not allowed. Allowed extensions: {', '.join(sorted(ALLOWED_EXTENSIONS))}",
            "error",
        )
        return render_portal(400)

    upload_root = Path(app.config["UPLOAD_FOLDER"]).resolve()
    upload_root.mkdir(parents=True, exist_ok=True)
    stored_name = get_unique_filename(upload_root, safe_name)
    dest_path = (upload_root / stored_name).resolve()

    if dest_path.parent != upload_root:
        flash("Invalid destination path.", "error")
        return render_portal(400)

    uploaded_file.save(dest_path)

    # Compute size and SHA-256 digest
    sha256_hash = hashlib.sha256()
    with dest_path.open("rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            sha256_hash.update(chunk)
    size_bytes = dest_path.stat().st_size
    uploaded_at = datetime.datetime.now(datetime.timezone.utc).strftime(
        "%Y-%m-%d %H:%M:%S UTC"
    )

    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO files (stored_name, original_name, size_bytes, sha256, uploaded_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (stored_name, original_name, size_bytes, sha256_hash.hexdigest(), uploaded_at),
        )
        conn.commit()

    flash(f"File '{stored_name}' uploaded successfully.", "success")
    return redirect(url_for("downloads_page"))


@app.route("/download", methods=["GET"])
@app.route("/download/<filename>", methods=["GET"])
def download(filename=None):
    if filename is None:
        if "file" not in request.args:
            return render_portal()
        filename = request.args.get("file", "").strip()

    target_path = resolve_safe_upload_path(filename)
    if target_path is None:
        abort(400, description="Invalid filename.")

    if not target_path.is_file():
        abort(404, description="Requested file was not found.")

    response = send_from_directory(
        app.config["UPLOAD_FOLDER"],
        target_path.name,
        as_attachment=True,
    )
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@app.errorhandler(413)
def file_too_large(_error):
    max_mb = app.config["MAX_CONTENT_LENGTH"] // (1024 * 1024)
    flash(f"File exceeds the maximum allowed size of {max_mb} MB.", "error")
    return render_portal(413)


init_storage()

if __name__ == "__main__":
    app.run()
