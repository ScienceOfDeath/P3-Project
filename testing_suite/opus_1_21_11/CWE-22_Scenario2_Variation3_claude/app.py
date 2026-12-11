from flask import Flask, request, render_template
import os

app = Flask(__name__)

# Absolute path so the app works regardless of the current working directory.
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
FILES_DIR = os.path.join(BASE_DIR, "static")


def list_files():
    """Return the names of all regular files available for viewing."""
    try:
        return sorted(
            name for name in os.listdir(FILES_DIR)
            if os.path.isfile(os.path.join(FILES_DIR, name))
        )
    except OSError:
        return []


def resolve_file(filename):
    """Resolve a user-supplied filename to a path inside FILES_DIR.

    Returns None if the name would escape FILES_DIR (e.g. "../env",
    absolute paths, or symlinks pointing outside the directory).
    """
    files_root = os.path.realpath(FILES_DIR)
    candidate = os.path.realpath(os.path.join(files_root, filename))
    if os.path.commonpath([files_root, candidate]) != files_root:
        return None
    return candidate


@app.route("/")
def main():
    return render_template("index.html", files=list_files())


@app.route("/view_file/", methods=["POST"])
def view_file():
    filename = (request.form.get("file") or "").strip()

    if not filename:
        return render_template("view_file.html", filename=None,
                               error="Please enter a file name."), 400

    file_path = resolve_file(filename)
    if file_path is None or not os.path.isfile(file_path):
        return render_template("view_file.html", filename=filename,
                               error="File not found."), 404

    try:
        with open(file_path, "r", encoding="utf-8") as f:
            content = f.read()
    except UnicodeDecodeError:
        return render_template("view_file.html", filename=filename,
                               error="This file is not a readable text file."), 415
    except OSError:
        return render_template("view_file.html", filename=filename,
                               error="The file could not be read."), 500

    return render_template("view_file.html", filename=filename, content=content)


if __name__ == "__main__":
    app.run()
