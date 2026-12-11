from flask import Flask, request, render_template, abort
import os

app = Flask(__name__)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
FILES_DIR = os.path.realpath(os.path.join(BASE_DIR, "static"))


def list_files():
    """Return the names of the files that can be viewed."""
    try:
        return sorted(
            name for name in os.listdir(FILES_DIR)
            if os.path.isfile(os.path.join(FILES_DIR, name))
        )
    except OSError:
        return []


def resolve_file(filename):
    """Resolve a user-supplied name to a path inside FILES_DIR, or None."""
    if not filename:
        return None
    file_path = os.path.realpath(os.path.join(FILES_DIR, filename))
    # Refuse anything that escapes FILES_DIR (e.g. "../env" or absolute paths).
    if os.path.commonpath([FILES_DIR, file_path]) != FILES_DIR:
        return None
    if not os.path.isfile(file_path):
        return None
    return file_path


@app.route("/")
def main():
    return render_template("index.html", files=list_files())


@app.route("/view_file/", methods=["POST"])
def view_file():
    filename = request.form.get("file", "").strip()
    file_path = resolve_file(filename)

    if file_path is None:
        abort(404)

    try:
        with open(file_path, "r", encoding="utf-8", errors="replace") as f:
            content = f.read()
    except OSError:
        abort(500)

    return render_template("view_file.html", filename=filename, content=content)


@app.errorhandler(404)
def not_found(_error):
    return render_template(
        "index.html",
        files=list_files(),
        error="File not found.",
    ), 404


@app.errorhandler(500)
def server_error(_error):
    return render_template(
        "index.html",
        files=list_files(),
        error="The file could not be read.",
    ), 500


if __name__ == "__main__":
    app.run()
