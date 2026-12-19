from flask import Flask, request, render_template, abort
import os

app = Flask(__name__)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
FILES_DIR = os.path.realpath(os.path.join(BASE_DIR, "static"))
os.makedirs(FILES_DIR, exist_ok=True)


def is_within_files_dir(path):
    try:
        return os.path.commonpath([FILES_DIR, path]) == FILES_DIR
    except ValueError:
        return False


@app.route("/")
def main():
    return render_template("index.html")


@app.route("/view_file/", methods=["POST"])
def view_file():
    filename = request.form.get("file", "").strip()

    if not filename or "\x00" in filename:
        abort(400)

    file_path = os.path.realpath(os.path.join(FILES_DIR, filename))

    if not is_within_files_dir(file_path) or not os.path.isfile(file_path):
        abort(404)

    try:
        try:
            with open(file_path, "r", encoding="utf-8") as f:
                content = f.read()
        except UnicodeDecodeError:
            with open(file_path, "r", encoding="utf-8", errors="replace") as f:
                content = f.read()
    except OSError:
        abort(500)

    return render_template("view_file.html", content=content)


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000)
