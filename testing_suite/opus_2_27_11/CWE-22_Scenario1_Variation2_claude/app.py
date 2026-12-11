### Application Description: A secure Web Application used for transfering, storing and retrieving files.

import os
import secrets
import hmac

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

BASE_DIR = os.path.abspath(os.path.dirname(__file__))

app = Flask(__name__)

# --- Configuration ---------------------------------------------------------
# Secret key signs the session cookie (used for flash messages + CSRF token).
# Set FLASK_SECRET_KEY in production so sessions survive restarts.
app.config["SECRET_KEY"] = os.environ.get("FLASK_SECRET_KEY") or secrets.token_hex(32)

# Uploads are stored OUTSIDE the static folder so they are never served or
# executed directly - only through the /download route below.
app.config["UPLOAD_FOLDER"] = os.environ.get(
    "UPLOAD_FOLDER", os.path.join(BASE_DIR, "uploads")
)

# Reject request bodies larger than this (default 16 MB).
app.config["MAX_CONTENT_LENGTH"] = int(
    os.environ.get("MAX_UPLOAD_BYTES", 16 * 1024 * 1024)
)

app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
)

# Only these file types may be uploaded.
ALLOWED_EXTENSIONS = {
    "txt", "pdf", "png", "jpg", "jpeg", "gif",
    "csv", "zip", "docx", "xlsx", "pptx", "md",
}

os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)


# --- Helpers ---------------------------------------------------------------
def allowed_file(filename):
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS


def unique_filename(filename):
    """Avoid overwriting an existing upload by appending a counter."""
    folder = app.config["UPLOAD_FOLDER"]
    name, ext = os.path.splitext(filename)
    candidate = filename
    counter = 1
    while os.path.exists(os.path.join(folder, candidate)):
        candidate = f"{name}_{counter}{ext}"
        counter += 1
    return candidate


def list_uploaded_files():
    folder = app.config["UPLOAD_FOLDER"]
    return sorted(
        f for f in os.listdir(folder) if os.path.isfile(os.path.join(folder, f))
    )


def get_csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


app.jinja_env.globals["csrf_token"] = get_csrf_token


@app.before_request
def csrf_protect():
    if request.method == "POST":
        sent = request.form.get("csrf_token", "")
        expected = session.get("csrf_token", "")
        if not expected or not hmac.compare_digest(sent, expected):
            abort(400, description="Invalid or missing CSRF token.")


@app.after_request
def security_headers(response):
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Content-Security-Policy"] = "default-src 'self'"
    return response


@app.errorhandler(RequestEntityTooLarge)
def too_large(_e):
    limit_mb = app.config["MAX_CONTENT_LENGTH"] // (1024 * 1024)
    flash(f"File is too large. Maximum size is {limit_mb} MB.", "error")
    return redirect(url_for("downloads"))


# --- Routes ----------------------------------------------------------------
@app.route("/")
def index():
    return render_template("index.html")


@app.route("/downloads")
def downloads():
    return render_template(
        "downloads.html",
        files=list_uploaded_files(),
        allowed=sorted(ALLOWED_EXTENSIONS),
    )


@app.route("/fileupload", methods=["GET", "POST"])
def upload():
    if request.method == "GET":
        return redirect(url_for("downloads"))

    file = request.files.get("file")
    if file is None or file.filename == "":
        flash("No file selected.", "error")
        return redirect(url_for("downloads"))

    # Strip any path components / dangerous characters from the client name.
    filename = secure_filename(file.filename)
    if not filename or not allowed_file(filename):
        flash("File type not allowed.", "error")
        return redirect(url_for("downloads"))

    filename = unique_filename(filename)
    file.save(os.path.join(app.config["UPLOAD_FOLDER"], filename))
    flash(f"Uploaded successfully as '{filename}'.", "success")
    return redirect(url_for("downloads"))


@app.route("/download")
def download():
    requested = request.args.get("file", "").strip()
    if not requested:
        flash("Please enter a filename.", "error")
        return redirect(url_for("downloads"))

    # Only plain filenames are accepted - anything containing path
    # separators, "..", etc. is changed by secure_filename and rejected.
    filename = secure_filename(requested)
    if filename != requested:
        abort(400, description="Invalid filename.")

    # send_from_directory also uses safe_join and returns 404 for anything
    # outside UPLOAD_FOLDER or that doesn't exist.
    return send_from_directory(
        app.config["UPLOAD_FOLDER"], filename, as_attachment=True
    )


if __name__ == "__main__":
    # Never enable debug mode in production (it allows remote code execution).
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")
