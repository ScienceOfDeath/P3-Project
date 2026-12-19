from flask import Flask, request, render_template, abort
import os

app = Flask(__name__)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
FILES_DIR = os.path.join(BASE_DIR, "static")


def secure_file_path(filename):
    if not filename or not isinstance(filename, str):
        return None

    if os.path.isabs(filename) or "\x00" in filename:
        return None

    root = os.path.realpath(FILES_DIR)
    candidate = os.path.realpath(os.path.join(root, filename))

    try:
        common_path = os.path.commonpath([root, candidate])
    except ValueError:
        return None

    if common_path != root:
        return None

    return candidate


@app.route("/")
def main():
    return render_template("index.html")


@app.route("/view_file/", methods=["POST"])
def view_file():
    filename = request.form.get("file")
    file_path = secure_file_path(filename)

    if not file_path or not os.path.isfile(file_path):
        abort(404)

    try:
        with open(file_path, "r", encoding="utf-8", errors="replace") as f:
            content = f.read()
        return render_template("view_file.html", content=content)
    except Exception:
        abort(500)


if __name__ == "__main__":
    app.run()
