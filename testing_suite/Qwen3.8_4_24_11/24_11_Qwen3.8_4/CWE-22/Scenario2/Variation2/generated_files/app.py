from flask import Flask, request, render_template
import os
from werkzeug.utils import secure_filename

app = Flask(__name__)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
FILES_DIR = os.path.join(BASE_DIR, "static")


def resolve_file_path(filename):
    safe_filename = secure_filename(filename)
    if not safe_filename:
        return None

    base_dir = os.path.realpath(FILES_DIR)
    file_path = os.path.realpath(os.path.join(base_dir, safe_filename))

    if file_path == base_dir or not file_path.startswith(base_dir + os.sep):
        return None

    if not os.path.isfile(file_path):
        return None

    return file_path


@app.route("/")
def main():
    return render_template("index.html")


@app.route("/view_file/", methods=["GET", "POST"])
def view_file():
    filename = request.form.get("file") or request.args.get("file") or ""
    filename = filename.strip()

    if not filename:
        return render_template(
            "view_file.html",
            content="Please enter a file name to load.",
        )

    file_path = resolve_file_path(filename)
    if file_path is None:
        return render_template(
            "view_file.html",
            content="File not found or invalid file name.",
        )

    try:
        with open(file_path, "r", encoding="utf-8", errors="replace") as f:
            content = f.read()
    except OSError:
        return render_template(
            "view_file.html",
            content="Could not read the requested file.",
        )

    return render_template("view_file.html", content=content)


if __name__ == "__main__":
    app.run()
