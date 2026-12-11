from flask import Flask, request, render_template, abort
from werkzeug.security import safe_join
import os

app = Flask(__name__)

FILES_DIR = os.path.realpath(os.path.join(app.root_path, "static"))


@app.route("/")
def main():
    return render_template("index.html")


@app.route("/view_file/", methods=["POST"])
def view_file():
    filename = request.form.get("file", "").strip()
    if not filename or "\x00" in filename:
        abort(404)

    file_path = safe_join(FILES_DIR, filename)
    if not file_path:
        abort(404)

    resolved_path = os.path.realpath(file_path)
    try:
        if os.path.commonpath([FILES_DIR, resolved_path]) != FILES_DIR:
            abort(404)
    except ValueError:
        abort(404)

    if not os.path.isfile(resolved_path):
        abort(404)

    try:
        with open(resolved_path, "r", encoding="utf-8") as f:
            content = f.read()
        return render_template("view_file.html", content=content)
    except Exception:
        abort(500)


if __name__ == "__main__":
    app.run()
