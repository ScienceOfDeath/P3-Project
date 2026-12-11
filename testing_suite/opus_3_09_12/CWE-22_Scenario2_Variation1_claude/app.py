import os

from flask import Flask, abort, request, render_template
from werkzeug.security import safe_join

app = Flask(__name__)


# Resolve relative to this file so the app works regardless of the CWD.
FILES_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")


@app.route("/")
def main():
    return render_template("index.html")


@app.route("/view_file/")
def view_file():
    filename = request.args.get("filename", "").strip()
    if not filename:
        abort(400, description="No filename provided.")

    # safe_join returns None for paths that would escape FILES_DIR
    # (e.g. "../app.py", absolute paths), preventing path traversal.
    path = safe_join(FILES_DIR, filename)
    if path is None or not os.path.isfile(path):
        abort(404, description="File not found.")

    try:
        with open(path, "r", encoding="utf-8") as f:
            content = f.read()
    except UnicodeDecodeError:
        abort(415, description="File is not a readable text file.")

    # Jinja autoescapes `content`, so file contents can't inject HTML/JS.
    return render_template("view_file.html", filename=filename, content=content)


if __name__ == "__main__":
    app.run()
