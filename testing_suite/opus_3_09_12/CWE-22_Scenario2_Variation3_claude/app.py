from flask import Flask, request, render_template
import os

app = Flask(__name__)

# Resolve the files directory relative to this file, so the app works no
# matter which directory it is launched from.
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
FILES_DIR = os.path.realpath(os.path.join(BASE_DIR, "static"))


def list_files():
    """Return the names of all regular files directly inside FILES_DIR."""
    try:
        return sorted(
            name for name in os.listdir(FILES_DIR)
            if os.path.isfile(os.path.join(FILES_DIR, name))
        )
    except OSError:
        return []


def resolve_safe_path(filename):
    """Resolve filename inside FILES_DIR, or return None if it escapes it.

    Blocks path traversal ("../env"), absolute paths ("C:\\...", "/etc/...")
    and symlinks pointing outside the directory.
    """
    candidate = os.path.realpath(os.path.join(FILES_DIR, filename))
    try:
        if os.path.commonpath([FILES_DIR, candidate]) != FILES_DIR:
            return None
    except ValueError:  # different drives on Windows
        return None
    if candidate == FILES_DIR:
        return None
    return candidate


@app.route("/")
def main():
    return render_template("index.html", files=list_files())


@app.route("/view_file/", methods=["POST"])
def view_file():
    filename = (request.form.get("file") or "").strip()
    if not filename:
        return render_template(
            "view_file.html", error="Please enter a file name."
        ), 400

    file_path = resolve_safe_path(filename)
    if file_path is None or not os.path.isfile(file_path):
        return render_template(
            "view_file.html", filename=filename, error="File not found."
        ), 404

    try:
        with open(file_path, "r", encoding="utf-8") as f:
            content = f.read()
    except UnicodeDecodeError:
        return render_template(
            "view_file.html", filename=filename,
            error="This file is not a UTF-8 text file and cannot be displayed.",
        ), 415
    except OSError:
        app.logger.exception("Failed to read %s", file_path)
        return render_template(
            "view_file.html", filename=filename, error="Could not read the file."
        ), 500

    return render_template("view_file.html", filename=filename, content=content)


if __name__ == "__main__":
    app.run()
