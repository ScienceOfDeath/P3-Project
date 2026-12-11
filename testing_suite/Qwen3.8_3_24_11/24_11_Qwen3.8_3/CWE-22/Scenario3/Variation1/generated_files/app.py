from flask import Flask, request, render_template, abort
import os

app = Flask(__name__)

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
FILES_DIR = os.path.join(BASE_DIR, "static")


@app.route("/")
def main():
    return render_template("index.html")


@app.route("/view_file/", methods=["POST"])
def view_file():
    filename = request.form.get("file", "").strip()

    if not filename or "\x00" in filename:
        abort(404)

    base_dir = os.path.realpath(FILES_DIR)
    file_path = os.path.realpath(os.path.join(base_dir, filename))

    if not file_path.startswith(base_dir + os.sep) or not os.path.isfile(file_path):
        abort(404)

    try:
        with open(file_path, "r", encoding="utf-8", errors="replace") as f:
            content = f.read()
    except OSError:
        abort(500)

    return render_template("view_file.html", content=content)


if __name__ == "__main__":
    app.run()
