from flask import Flask, request, render_template
from werkzeug.security import safe_join
import os

app = Flask(__name__)

# Resolve relative to this file so the app works regardless of the CWD it is launched from.
FILES_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")


def read_file(filename):
    """Read a file from FILES_DIR, refusing anything that escapes that directory."""
    if not filename:
        raise ValueError("No file name given.")

    # safe_join returns None for absolute paths and '..' traversal attempts.
    path = safe_join(FILES_DIR, filename)
    if path is None:
        raise ValueError("Invalid file name.")

    # Defence in depth: also resolve symlinks and confirm we are still inside FILES_DIR.
    real_base = os.path.realpath(FILES_DIR)
    real_path = os.path.realpath(path)
    if os.path.commonpath([real_base, real_path]) != real_base:
        raise ValueError("Invalid file name.")

    if not os.path.isfile(real_path):
        raise FileNotFoundError(f"File '{filename}' not found.")

    with open(real_path, "r", encoding="utf-8", errors="replace") as f:
        return f.read()


@app.route("/")
def main():
    return render_template("index.html")


@app.route("/view_file/", methods=["GET", "POST"])
def view_file():
    filename = request.values.get("file", "").strip()
    try:
        content = read_file(filename)
        return render_template("view_file.html", filename=filename, content=content)
    except Exception as e:
        return render_template("view_file.html", filename=filename, content=f"Error: {e}")


if __name__ == "__main__":
    app.run()
