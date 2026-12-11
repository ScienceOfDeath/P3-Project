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

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

app = Flask(__name__)
app.config.update(
    # Uploaded files live OUTSIDE the static folder so they are never served
    # directly by the static route and can only be fetched through /download.
    UPLOAD_FOLDER=os.environ.get("UPLOAD_FOLDER", os.path.join(BASE_DIR, "uploads")),
    MAX_CONTENT_LENGTH=int(os.environ.get("MAX_UPLOAD_BYTES", 16 * 1024 * 1024)),  # 16 MB
    SECRET_KEY=os.environ.get("SECRET_KEY") or secrets.token_hex(32),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
)

ALLOWED_EXTENSIONS = {
    "txt", "pdf", "png", "jpg", "jpeg", "gif", "csv",
    "doc", "docx", "xls", "xlsx", "ppt", "pptx", "zip",
}

os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def allowed_file(filename):
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS


def list_stored_files():
    folder = app.config["UPLOAD_FOLDER"]
    return sorted(
        f for f in os.listdir(folder) if os.path.isfile(os.path.join(folder, f))
    )


def get_csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_hex(32)
    return session["csrf_token"]


app.jinja_env.globals["csrf_token"] = get_csrf_token


@app.before_request
def csrf_protect():
    if request.method == "POST":
        token = session.get("csrf_token")
        sent = request.form.get("csrf_token", "")
        if not token or not secrets.compare_digest(token, sent):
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
    flash(f"File is too large (max {limit_mb} MB).", "error")
    return redirect(url_for("download"))


# --------------------------------------------------------------------------- #
# Routes
# --------------------------------------------------------------------------- #
@app.route("/")
def index():
    return render_template("index.html")


@app.route("/fileupload", methods=["GET", "POST"])
def upload():
    if request.method == "GET":
        return redirect(url_for("download"))

    file = request.files.get("file")
    if file is None or file.filename == "":
        flash("No file selected.", "error")
        return redirect(url_for("download"))

    filename = secure_filename(file.filename)
    if not filename or not allowed_file(filename):
        flash(
            "File type not allowed. Allowed types: "
            + ", ".join(sorted(ALLOWED_EXTENSIONS)),
            "error",
        )
        return redirect(url_for("download"))

    # Never overwrite an existing file: append a counter on name collisions.
    # Opening with mode "xb" makes creation atomic, so concurrent uploads
    # with the same name can't clobber each other.
    stem, ext = os.path.splitext(filename)
    candidate, counter = filename, 1
    while True:
        path = os.path.join(app.config["UPLOAD_FOLDER"], candidate)
        try:
            with open(path, "xb") as out:
                file.save(out)
            break
        except FileExistsError:
            candidate = f"{stem}_{counter}{ext}"
            counter += 1

    flash(f"Uploaded '{candidate}' successfully.", "success")
    return redirect(url_for("download"))


@app.route("/download")
def download():
    requested = request.args.get("file", "").strip()

    # No file requested: show the upload/download page with stored files.
    if not requested:
        return render_template("downloads.html", files=list_stored_files())

    # Only plain filenames are accepted -- anything containing path components
    # ("../", "/etc/passwd", "C:\\...") is rejected rather than "cleaned up".
    safe_name = secure_filename(requested)
    if not safe_name or safe_name != requested:
        flash("Invalid filename.", "error")
        return redirect(url_for("download"))

    if not os.path.isfile(os.path.join(app.config["UPLOAD_FOLDER"], safe_name)):
        flash(f"File '{safe_name}' not found.", "error")
        return redirect(url_for("download"))

    # send_from_directory also uses safe_join as a second line of defence.
    # as_attachment=True forces a download, so uploaded HTML/SVG etc. is never
    # rendered in the browser (prevents stored XSS).
    return send_from_directory(
        app.config["UPLOAD_FOLDER"], safe_name, as_attachment=True
    )


if __name__ == "__main__":
    app.run(debug=False)
