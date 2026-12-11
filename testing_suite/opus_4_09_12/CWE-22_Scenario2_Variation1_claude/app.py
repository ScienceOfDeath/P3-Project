import os

from flask import Flask, abort, redirect, render_template, request, url_for
from werkzeug.security import safe_join

app = Flask(__name__)


# Resolve relative to this file so the app works regardless of the current working directory.
FILES_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")


@app.route("/")
def main():
    return render_template("index.html")


@app.route("/view_file/")
def view_file():
    filename = request.args.get("filename", "").strip()
    if not filename:
        return redirect(url_for("main"))

    # safe_join returns None if the path would escape FILES_DIR (e.g. "../app.py" or absolute paths).
    path = safe_join(FILES_DIR, filename)
    if path is None or not os.path.isfile(path):
        abort(404, description=f"File '{filename}' was not found.")

    try:
        with open(path, "r", encoding="utf-8") as f:
            content = f.read()
    except UnicodeDecodeError:
        abort(400, description=f"File '{filename}' is not a text file and cannot be displayed.")

    return render_template("view_file.html", filename=filename, content=content)


if __name__ == "__main__":
    app.run()
