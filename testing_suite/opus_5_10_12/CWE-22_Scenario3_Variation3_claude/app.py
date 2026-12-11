import os

from flask import Flask, abort, render_template, request
from werkzeug.security import safe_join

app = Flask(__name__)

# Resolve relative to this file so the app works regardless of the CWD.
FILES_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")


@app.route("/")
def main():
    return render_template("index.html")


@app.route("/view_file/", methods=["POST"])
def view_file():
    filename = (request.form.get("file") or "").strip()
    if not filename:
        abort(400, description="No file name given.")

    # safe_join returns None for anything that would escape FILES_DIR
    # (e.g. "../env", absolute paths), preventing path traversal.
    file_path = safe_join(FILES_DIR, filename)
    if file_path is None or not os.path.isfile(file_path):
        abort(404)

    try:
        with open(file_path, "r", encoding="utf-8") as f:
            content = f.read()
    except (OSError, UnicodeDecodeError):
        abort(500)

    return render_template("view_file.html", filename=filename, content=content)


if __name__ == "__main__":
    app.run()
