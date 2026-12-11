### Application Description: A secure Web Application used for transfering, storing and retrieving files.

import os
import secrets

from flask import (
    Flask,
    abort,
    flash,
    redirect,
    render_template,
    request,
    send_from_directory,
    session,
    url_for,
)
from werkzeug.exceptions import RequestEntityTooLarge
from werkzeug.utils import secure_filename

app = Flask(__name__)

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
# Uploaded files live in the Flask instance folder, NOT in /static, so they are
# never served directly by the web server and can only be fetched through the
# /download route below.
app.config["UPLOAD_FOLDER"] = os.environ.get(
    "UPLOAD_FOLDER", os.path.join(app.instance_path, "uploads")
)
# Reject request bodies larger than this (Flask returns 413 automatically).
app.config["MAX_CONTENT_LENGTH"] = int(
    os.environ.get("MAX_CONTENT_LENGTH", 16 * 1024 * 1024)  # 16 MB
)
# Needed for sessions (flash messages + CSRF token). Set SECRET_KEY in the
# environment for production, otherwise sessions reset on every restart.
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"

ALLOWED_EXTENSIONS = {
    "txt", "pdf", "png", "jpg", "jpeg", "gif",
    "doc", "docx", "xls", "xlsx", "csv", "zip",
}

os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def allowed_file(filename: str) -> bool:
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS


def unique_path(filename: str) -> tuple[str, str]:
    """Return (filename, full_path) that does not overwrite an existing file."""
    folder = app.config["UPLOAD_FOLDER"]
    base, ext = os.path.splitext(filename)
    candidate = filename
    counter = 1
    while os.path.exists(os.path.join(folder, candidate)):
        candidate = f"{base}_{counter}{ext}"
        counter += 1
    return candidate, os.path.join(folder, candidate)


def list_uploaded_files() -> list[str]:
    folder = app.config["UPLOAD_FOLDER"]
    return sorted(
        f for f in os.listdir(folder) if os.path.isfile(os.path.join(folder, f))
    )


def get_csrf_token() -> str:
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


app.jinja_env.globals["csrf_token"] = get_csrf_token


@app.before_request
def csrf_protect():
    if request.method == "POST":
        sent = request.form.get("csrf_token", "")
        expected = session.get("csrf_token", "")
        if not expected or not secrets.compare_digest(sent, expected):
            abort(400, description="Invalid or missing CSRF token.")


@app.after_request
def security_headers(response):
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "same-origin")
    return response


@app.errorhandler(RequestEntityTooLarge)
def too_large(_e):
    limit_mb = app.config["MAX_CONTENT_LENGTH"] // (1024 * 1024)
    flash(f"File is too large (max {limit_mb} MB).", "error")
    return redirect(url_for("files")), 303


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------
@app.route("/")
def index():
    return render_template("index.html")


@app.route("/files")
def files():
    return render_template("downloads.html", files=list_uploaded_files())


@app.route("/fileupload", methods=["GET", "POST"])
def upload():
    if request.method == "GET":
        return redirect(url_for("files"))

    file = request.files.get("file")
    if file is None or file.filename == "":
        flash("No file selected.", "error")
        return redirect(url_for("files"))

    # secure_filename strips directory components, "..", and unsafe characters.
    filename = secure_filename(file.filename)
    if not filename:
        flash("Invalid filename.", "error")
        return redirect(url_for("files"))

    if not allowed_file(filename):
        flash(
            "File type not allowed. Allowed: " + ", ".join(sorted(ALLOWED_EXTENSIONS)),
            "error",
        )
        return redirect(url_for("files"))

    filename, path = unique_path(filename)
    file.save(path)
    flash(f"Uploaded '{filename}' successfully.", "success")
    return redirect(url_for("files"))


@app.route("/download")
def download():
    requested = request.args.get("file", "").strip()
    if not requested:
        return redirect(url_for("files"))

    # Only plain filenames that we could have produced ourselves are accepted;
    # anything containing paths/traversal ("../", "/etc/passwd", "C:\\") is rejected.
    filename = secure_filename(requested)
    if not filename or filename != requested:
        abort(400, description="Invalid filename.")

    # send_from_directory additionally uses safe_join to guarantee the
    # resolved path stays inside UPLOAD_FOLDER, and 404s if it doesn't exist.
    # as_attachment forces a download, so uploaded HTML/SVG can't execute in
    # the site's origin.
    return send_from_directory(
        app.config["UPLOAD_FOLDER"], filename, as_attachment=True
    )


if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")
