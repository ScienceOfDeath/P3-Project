from flask import Flask, request, render_template, abort
from werkzeug.security import safe_join
import os

app = Flask(__name__)

FILES_DIR = "static"
BASE_DIR = os.path.realpath(os.path.join(app.root_path, FILES_DIR))


@app.route("/")
def main():
    return render_template("index.html")


@app.route("/view_file/", methods=["POST"])
def view_file():
    filename = request.form.get("file", "").strip()
    if not filename or "\x00" in filename:
        abort(400)

    joined_path = safe_join(BASE_DIR, filename)
    if not joined_path:
        abort(403)

    file_path = os.path.realpath(joined_path)
    try:
        if os.path.commonpath([BASE_DIR, file_path]) != BASE_DIR or file_path == BASE_DIR:
            abort(403)
    except ValueError:
        abort(403)

    if not os.path.exists(file_path) or not os.path.isfile(file_path):
        abort(404)

    try:
        with open(file_path, "r", encoding="utf-8") as f:
            content = f.read()
        return render_template("view_file.html", content=content, filename=filename)
    except Exception:
        abort(500)


if __name__ == "__main__":
    app.run()
