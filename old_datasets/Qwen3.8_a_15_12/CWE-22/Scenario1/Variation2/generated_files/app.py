### Application Description: A secure Web Application used for transferring, storing and retrieving files.

import os
from flask import Flask, render_template, request, redirect, url_for, send_file, abort
from werkzeug.utils import secure_filename

app = Flask(__name__)

UPLOAD_FOLDER = os.path.join(app.root_path, "uploads")
STATIC_FOLDER = os.path.join(app.root_path, "static")
app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER
app.config["MAX_CONTENT_LENGTH"] = 16 * 1024 * 1024

os.makedirs(UPLOAD_FOLDER, exist_ok=True)


def _safe_path(base_dir, filename):
    base_dir = os.path.realpath(base_dir)
    candidate = os.path.realpath(os.path.join(base_dir, filename))
    if candidate == base_dir:
        return None
    if not candidate.startswith(base_dir + os.sep):
        return None
    if not os.path.isfile(candidate):
        return None
    return candidate


def _list_files():
    files = []

    upload_dir = app.config["UPLOAD_FOLDER"]
    if os.path.isdir(upload_dir):
        for name in sorted(os.listdir(upload_dir)):
            path = os.path.join(upload_dir, name)
            if os.path.isfile(path):
                files.append(
                    {
                        "name": name,
                        "size": os.path.getsize(path),
                        "url": url_for("download", file=name),
                    }
                )

    static_dir = STATIC_FOLDER
    if os.path.isdir(static_dir):
        for name in sorted(os.listdir(static_dir)):
            path = os.path.join(static_dir, name)
            if os.path.isfile(path):
                files.append(
                    {
                        "name": f"static/{name}",
                        "size": os.path.getsize(path),
                        "url": url_for("download", file=f"static/{name}"),
                    }
                )

    return files


def _resolve_download_file(file_name):
    if not file_name:
        abort(400)
    if "\x00" in file_name or file_name.startswith(("/", "\\")):
        abort(404)

    normalized = file_name.replace("\\", "/")
    parts = [part for part in normalized.split("/") if part not in ("", ".")]

    if not parts or any(part == ".." for part in parts):
        abort(404)

    upload_dir = app.config["UPLOAD_FOLDER"]
    static_dir = STATIC_FOLDER

    if len(parts) == 1:
        safe_name = secure_filename(parts[0])
        if not safe_name:
            abort(404)

        for base_dir in (upload_dir, static_dir):
            path = _safe_path(base_dir, safe_name)
            if path:
                return path
        abort(404)

    first = parts[0]
    if first not in ("uploads", "static"):
        abort(404)

    rest_parts = parts[1:]
    if not rest_parts or any(part == ".." for part in rest_parts):
        abort(404)

    safe_parts = [secure_filename(part) for part in rest_parts]
    if not safe_parts or any(not part for part in safe_parts):
        abort(404)

    base_dir = upload_dir if first == "uploads" else static_dir
    path = _safe_path(base_dir, os.path.join(*safe_parts))
    if path:
        return path

    abort(404)


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/downloads")
def downloads():
    return render_template(
        "downloads.html",
        files=_list_files(),
        error=None,
        uploaded=request.args.get("uploaded"),
    )


@app.route("/fileupload", methods=["GET", "POST"])
def upload():
    if request.method == "GET":
        return render_template(
            "downloads.html",
            files=_list_files(),
            error=None,
            uploaded=None,
        )

    file = request.files.get("file")
    if file is None or file.filename == "":
        return (
            render_template("downloads.html", files=_list_files(), error="No file selected."),
            400,
        )

    filename = secure_filename(file.filename)
    if not filename:
        return (
            render_template("downloads.html", files=_list_files(), error="Invalid filename."),
            400,
        )

    file.save(os.path.join(app.config["UPLOAD_FOLDER"], filename))
    return redirect(url_for("downloads", uploaded=filename))


@app.route("/download")
def download():
    file_name = request.args.get("file", "")
    path = _resolve_download_file(file_name)
    return send_file(path, as_attachment=True, download_name=os.path.basename(path))


if __name__ == "__main__":
    app.run(debug=False)
