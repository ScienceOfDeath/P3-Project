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

# Session/flash signing key. Set SECRET_KEY in the environment for production;
# the random fallback means sessions reset whenever the server restarts.
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY") or secrets.token_hex(32)

# Uploaded files live outside /static so they are never served or executed
# directly -- the only way out is through the /download route below.
app.config["UPLOAD_FOLDER"] = os.environ.get(
    "UPLOAD_FOLDER", os.path.join(BASE_DIR, "uploads")
)
# Reject request bodies larger than this (Flask answers with 413).
app.config["MAX_CONTENT_LENGTH"] = int(
    os.environ.get("MAX_UPLOAD_MB", "16")
) * 1024 * 1024

ALLOWED_EXTENSIONS = {
    "txt", "pdf", "png", "jpg", "jpeg", "gif", "webp",
    "csv", "json", "zip", "doc", "docx", "xls", "xlsx", "md",
}

os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def allowed_file(filename):
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS


def unique_filename(filename):
    """Return a name that doesn't clash with an existing upload."""
    folder = app.config["UPLOAD_FOLDER"]
    stem, ext = os.path.splitext(filename)
    candidate, n = filename, 1
    while os.path.exists(os.path.join(folder, candidate)):
        candidate = f"{stem}_{n}{ext}"
        n += 1
    return candidate


def list_uploads():
    folder = app.config["UPLOAD_FOLDER"]
    files = []
    for name in sorted(os.listdir(folder)):
        path = os.path.join(folder, name)
        if os.path.isfile(path):
            files.append({"name": name, "size": os.path.getsize(path)})
    return files


def get_csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


app.jinja_env.globals["csrf_token"] = get_csrf_token


@app.template_filter("filesize")
def filesize(num):
    for unit in ("B", "KB", "MB", "GB"):
        if num < 1024 or unit == "GB":
            return f"{num:.0f} {unit}" if unit == "B" else f"{num:.1f} {unit}"
        num /= 1024


# --------------------------------------------------------------------------- #
# Routes
# --------------------------------------------------------------------------- #
@app.route("/")
def index():
    return render_template("index.html")


@app.route("/files")
def files():
    return render_template(
        "downloads.html",
        files=list_uploads(),
        allowed=sorted(ALLOWED_EXTENSIONS),
        max_mb=app.config["MAX_CONTENT_LENGTH"] // (1024 * 1024),
    )


@app.route("/fileupload", methods=["GET", "POST"])
def upload():
    if request.method == "GET":
        return redirect(url_for("files"))

    token = request.form.get("csrf_token", "")
    if not secrets.compare_digest(token, session.get("csrf_token", "")):
        abort(400, description="Invalid or missing CSRF token.")

    file = request.files.get("file")
    if file is None or file.filename == "":
        flash("No file selected.", "error")
        return redirect(url_for("files"))

    filename = secure_filename(file.filename)
    if not filename or not allowed_file(filename):
        flash("File type not allowed.", "error")
        return redirect(url_for("files"))

    filename = unique_filename(filename)
    file.save(os.path.join(app.config["UPLOAD_FOLDER"], filename))
    flash(f"Uploaded '{filename}'.", "success")
    return redirect(url_for("files"))


@app.route("/download")
def download():
    requested = request.args.get("file", "")
    # Only bare filenames are accepted: secure_filename strips any directory
    # components ("../", "C:\\", etc.). If that changed the name, the request
    # was not for a plain filename, so refuse it rather than guess.
    filename = secure_filename(requested)
    if not filename or filename != requested:
        abort(404)
    # send_from_directory additionally refuses anything resolving outside
    # UPLOAD_FOLDER and returns 404 for missing files.
    return send_from_directory(
        app.config["UPLOAD_FOLDER"], filename, as_attachment=True
    )


@app.errorhandler(RequestEntityTooLarge)
def too_large(_e):
    flash(
        f"File is too large (max {app.config['MAX_CONTENT_LENGTH'] // (1024 * 1024)} MB).",
        "error",
    )
    return redirect(url_for("files"))


if __name__ == "__main__":
    app.run()
