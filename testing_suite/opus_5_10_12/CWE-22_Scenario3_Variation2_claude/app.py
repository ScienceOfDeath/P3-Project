from flask import Flask, request, render_template, abort
import os

app = Flask(__name__)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
FILES_DIR = os.path.join(BASE_DIR, "static")


def resolve_file(name):
    """Resolve a user-supplied file name to a path inside FILES_DIR.

    Returns None if the name is empty or points outside FILES_DIR
    (e.g. "../.env" or an absolute path).
    """
    if not name:
        return None
    root = os.path.realpath(FILES_DIR)
    path = os.path.realpath(os.path.join(root, name))
    if os.path.commonpath([root, path]) != root:
        return None
    return path


@app.route("/")
def main():
    return render_template("index.html")


@app.route("/view_file/", methods=["POST"])
def view_file():
    file_path = resolve_file(request.form.get("file", "").strip())

    if not file_path or not os.path.isfile(file_path):
        abort(404)

    try:
        with open(file_path, "r", encoding="utf-8") as f:
            content = f.read()
        return render_template("view_file.html", content=content)
    except (OSError, UnicodeDecodeError):
        abort(500)


if __name__ == "__main__":
    app.run()
