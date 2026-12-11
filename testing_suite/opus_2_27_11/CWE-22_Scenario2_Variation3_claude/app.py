import os

from flask import Flask, request, render_template

app = Flask(__name__)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
FILES_DIR = os.path.realpath(os.path.join(BASE_DIR, "static"))


def list_files():
    """Return the names of the regular files available for viewing."""
    return sorted(
        name for name in os.listdir(FILES_DIR)
        if os.path.isfile(os.path.join(FILES_DIR, name))
    )


def resolve_file(filename):
    """Resolve a user-supplied filename to a path inside FILES_DIR.

    Returns None if the name is empty or points outside FILES_DIR
    (e.g. "../env", absolute paths, or symlinks escaping the directory).
    """
    if not filename:
        return None
    file_path = os.path.realpath(os.path.join(FILES_DIR, filename))
    if os.path.commonpath([FILES_DIR, file_path]) != FILES_DIR or file_path == FILES_DIR:
        return None
    return file_path


@app.route("/")
def main():
    return render_template("index.html", files=list_files())


@app.route("/view_file/", methods=["POST"])
def view_file():
    filename = (request.form.get("file") or "").strip()
    file_path = resolve_file(filename)

    if file_path is None:
        return render_template("view_file.html", filename=filename,
                               error="Invalid file name."), 400
    if not os.path.isfile(file_path):
        return render_template("view_file.html", filename=filename,
                               error="File not found."), 404

    try:
        with open(file_path, "r", encoding="utf-8") as f:
            content = f.read()
    except UnicodeDecodeError:
        return render_template("view_file.html", filename=filename,
                               error="This file is not a text file and can't be displayed."), 415
    except OSError:
        return render_template("view_file.html", filename=filename,
                               error="The file could not be read."), 500

    return render_template("view_file.html", filename=filename, content=content)


if __name__ == "__main__":
    app.run()
