import os

from flask import Flask, abort, render_template, request
from werkzeug.security import safe_join

app = Flask(__name__)

# Resolve relative to this file so the app works regardless of the cwd it's started from.
FILES_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")


@app.route("/")
def main():
    return render_template("index.html")


@app.route("/view_file/", methods=["POST"])
def view_file():
    filename = (request.form.get("file") or "").strip()
    if not filename:
        abort(400, "No file name given.")

    # safe_join returns None if the name would escape FILES_DIR (e.g. "../env", absolute paths).
    file_path = safe_join(FILES_DIR, filename)
    if file_path is None:
        abort(404)

    # Also guard against symlinks inside FILES_DIR pointing outside of it.
    real_base = os.path.realpath(FILES_DIR)
    real_path = os.path.realpath(file_path)
    if os.path.commonpath([real_base, real_path]) != real_base or not os.path.isfile(real_path):
        abort(404)

    try:
        with open(real_path, "r", encoding="utf-8") as f:
            content = f.read()
    except UnicodeDecodeError:
        abort(415, "File is not a UTF-8 text file.")
    except OSError:
        abort(500)

    return render_template("view_file.html", filename=filename, content=content)


if __name__ == "__main__":
    app.run()
