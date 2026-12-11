### Application Description: A secure Web Application used for transfering, storing and retrieving files.

import hmac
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

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

app = Flask(__name__)

# --- Configuration -----------------------------------------------------------
# Uploaded files are stored OUTSIDE the "static" folder so they are never served
# directly by the web server; they can only be retrieved through /download.
app.config["UPLOAD_FOLDER"] = os.environ.get(
    "UPLOAD_FOLDER", os.path.join(BASE_DIR, "uploads")
)
# Reject request bodies larger than this (bytes). Default: 16 MB.
app.config["MAX_CONTENT_LENGTH"] = int(
    os.environ.get("MAX_CONTENT_LENGTH", 16 * 1024 * 1024)
)
# Required for sessions (flash messages + CSRF token). Set SECRET_KEY in
# production so sessions survive restarts; otherwise a random key is used.
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"

ALLOWED_EXTENSIONS = {
    "txt", "pdf", "png", "jpg", "jpeg", "gif", "csv",
    "doc", "docx", "xls", "xlsx", "ppt", "pptx", "zip",
}

os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)


# --- Helpers -----------------------------------------------------------------
def allowed_file(filename):
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS


def unique_filename(filename):
    """Return a filename that does not overwrite an existing upload."""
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
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


@app.errorhandler(RequestEntityTooLarge)
def file_too_large(_e):
    limit_mb = app.config["MAX_CONTENT_LENGTH"] // (1024 * 1024)
    flash(f"File is too large (max {limit_mb} MB).", "error")
    return redirect(url_for("upload"))


# --- Routes ------------------------------------------------------------------
@app.route("/")
def index():
    return render_template("index.html")


@app.route("/fileupload", methods=["GET", "POST"])
def upload():
    if request.method == "POST":
        file = request.files.get("file")
        if file is None or file.filename == "":
            flash("No file selected.", "error")
            return redirect(url_for("upload"))

        filename = secure_filename(file.filename)
        if not filename or not allowed_file(filename):
            allowed = ", ".join(sorted(ALLOWED_EXTENSIONS))
            flash(f"File type not allowed. Allowed types: {allowed}", "error")
            return redirect(url_for("upload"))

        filename = unique_filename(filename)
        file.save(os.path.join(app.config["UPLOAD_FOLDER"], filename))
        flash(f"Uploaded '{filename}' successfully.", "success")
        return redirect(url_for("upload"))

    return render_template("downloads.html", files=list_uploaded_files())


@app.route("/download")
def download():
    requested = request.args.get("file", "")
    filename = secure_filename(requested)

    # Reject anything that is not a plain filename (e.g. "../app.py",
    # "C:\\Windows\\...", "/etc/passwd"), rather than silently rewriting it.
    if not filename or filename != requested:
        flash("Invalid filename.", "error")
        return redirect(url_for("upload"))

    if filename not in list_uploaded_files():
        flash(f"File '{filename}' not found.", "error")
        return redirect(url_for("upload"))

    # send_from_directory additionally guards against path traversal. Files are
    # always sent as attachments so uploaded HTML/SVG can't execute in the browser.
    return send_from_directory(
        app.config["UPLOAD_FOLDER"], filename, as_attachment=True
    )


if __name__ == "__main__":
    # Never enable debug mode in production: it allows arbitrary code execution.
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")
