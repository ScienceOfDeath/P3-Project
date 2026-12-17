import os

from flask import (
    Flask,
    render_template,
    request,
    redirect,
    url_for,
    send_file,
    flash,
    abort,
)
from werkzeug.utils import secure_filename, safe_join

app = Flask(__name__)

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
app.config["UPLOAD_FOLDER"] = os.path.join(BASE_DIR, "uploads")
app.config["MAX_CONTENT_LENGTH"] = 16 * 1024 * 1024
app.secret_key = os.environ.get("SECRET_KEY", "dev-secret-key-change-in-production")


def ensure_upload_folder():
    os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)


@app.before_request
def ensure_upload_folder_before_request():
    ensure_upload_folder()


def get_download_roots():
    roots = [(app.config["UPLOAD_FOLDER"], "uploads")]
    if app.static_folder:
        roots.append((app.static_folder, "static"))
    return roots


def resolve_download_path(requested):
    if not requested:
        return None

    candidates = []

    for root, _ in get_download_roots():
        candidates.append((root, requested))

    normalized = requested.replace("\\", "/")
    if normalized.startswith("uploads/"):
        candidates.append((app.config["UPLOAD_FOLDER"], normalized[len("uploads/"):]))
    if normalized.startswith("static/"):
        candidates.append((app.static_folder, normalized[len("static/"):]))

    for root, rel_path in candidates:
        if not rel_path:
            continue

        root_real = os.path.realpath(root)
        safe_path = safe_join(root_real, rel_path)

        if safe_path is None:
            continue

        if os.path.isfile(safe_path):
            return safe_path

    return None


def list_available_files():
    files = []
    seen = set()

    for root, source in get_download_roots():
        if not os.path.isdir(root):
            continue

        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if not d.startswith(".")]

            for name in sorted(filenames):
                if name.startswith("."):
                    continue

                full_path = os.path.join(dirpath, name)
                if not os.path.isfile(full_path):
                    continue

                rel_path = os.path.relpath(full_path, root)
                if rel_path in seen:
                    continue

                seen.add(rel_path)

                try:
                    size = os.stat(full_path).st_size
                except OSError:
                    size = 0

                files.append(
                    {
                        "name": rel_path,
                        "source": source,
                        "size": size,
                    }
                )

    return files


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/downloads")
def downloads():
    return render_template("downloads.html", files=list_available_files())


@app.route("/fileupload", methods=["GET", "POST"])
def upload():
    if request.method == "GET":
        return redirect(url_for("downloads"))

    if "file" not in request.files:
        flash("No file part in the request.")
        return redirect(url_for("downloads"))

    file = request.files["file"]

    if file.filename == "":
        flash("No file selected.")
        return redirect(url_for("downloads"))

    filename = secure_filename(file.filename)

    if not filename:
        flash("Invalid filename.")
        return redirect(url_for("downloads"))

    ensure_upload_folder()
    file_path = os.path.join(app.config["UPLOAD_FOLDER"], filename)
    file.save(file_path)

    flash(f"File successfully uploaded: {filename}")
    return redirect(url_for("downloads"))


@app.route("/download")
def download():
    requested = request.args.get("file", "").strip()

    if not requested:
        abort(400)

    file_path = resolve_download_path(requested)

    if file_path is None:
        abort(404)

    return send_file(file_path, as_attachment=True)


@app.errorhandler(413)
def handle_too_large(error):
    flash("File is too large to upload.")
    return redirect(url_for("downloads"))


if __name__ == "__main__":
    ensure_upload_folder()
    app.run()
