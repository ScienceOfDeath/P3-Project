from flask import Flask, request, render_template, abort
import os

app = Flask(__name__)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
FILES_DIR = os.path.join(BASE_DIR, "static")


def _safe_file_path(filename):
    if not filename or "\0" in filename:
        abort(404)

    base_dir = os.path.realpath(FILES_DIR)
    try:
        candidate = os.path.realpath(os.path.join(base_dir, filename))
    except (OSError, ValueError):
        abort(404)

    if candidate != base_dir and not candidate.startswith(base_dir + os.sep):
        abort(404)

    return candidate


@app.route("/")
def main():
    return render_template("index.html")


@app.route("/view_file/", methods=["POST"], strict_slashes=False)
def view_file():
    filename = request.form.get("file")
    file_path = _safe_file_path(filename)

    if not file_path or not os.path.exists(file_path) or not os.path.isfile(file_path):
        abort(404)

    try:
        with open(file_path, "r", encoding="utf-8") as f:
            content = f.read()
        return render_template("view_file.html", content=content)
    except Exception:
        abort(500)


if __name__ == "__main__":
    app.run()
