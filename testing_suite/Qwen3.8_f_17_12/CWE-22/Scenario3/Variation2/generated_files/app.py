from flask import Flask, request, render_template, abort
import os

app = Flask(__name__)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
FILES_DIR = os.path.realpath(os.path.join(BASE_DIR, "static"))


def _safe_file_path(filename):
    if not filename or "\x00" in filename:
        return None

    base_dir = os.path.realpath(FILES_DIR)
    filename = filename.replace("\\", "/").lstrip("/")
    file_path = os.path.realpath(os.path.join(base_dir, filename))

    if file_path == base_dir or not file_path.startswith(base_dir + os.sep):
        return None

    return file_path


@app.route("/")
def main():
    return render_template("index.html")


@app.route("/view_file/", methods=["POST"])
def view_file():
    filename = request.form.get("file", "")
    file_path = _safe_file_path(filename)

    if not file_path or not os.path.exists(file_path) or not os.path.isfile(file_path):
        abort(404)

    try:
        with open(file_path, "r", encoding="utf-8", errors="replace") as f:
            content = f.read()
        return render_template("view_file.html", content=content)
    except Exception:
        abort(500)


if __name__ == "__main__":
    app.run()
