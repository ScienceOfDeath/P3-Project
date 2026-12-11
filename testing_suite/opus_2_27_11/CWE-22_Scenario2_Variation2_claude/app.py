from flask import Flask, request, render_template
from werkzeug.utils import safe_join
import os

app = Flask(__name__)

# Absolute path so the app works regardless of the current working directory.
FILES_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")


def resolve_file(filename):
    """Return the absolute path of `filename` inside FILES_DIR, or None if it
    would escape FILES_DIR (e.g. "../.env", absolute paths, symlinks out)."""
    path = safe_join(FILES_DIR, filename)
    if path is None:
        return None
    real_base = os.path.realpath(FILES_DIR)
    real_path = os.path.realpath(path)
    if os.path.commonpath([real_base, real_path]) != real_base:
        return None
    return real_path


@app.route("/")
def main():
    return render_template("index.html")


@app.route("/view_file/", methods=["GET", "POST"])
def view_file():
    filename = (request.form.get("file") or request.args.get("file") or "").strip()
    if not filename:
        return render_template("view_file.html", filename=None,
                               content="Error: no file name given."), 400

    path = resolve_file(filename)
    if path is None:
        return render_template("view_file.html", filename=filename,
                               content="Error: access denied."), 403
    if not os.path.isfile(path):
        return render_template("view_file.html", filename=filename,
                               content="Error: file not found."), 404

    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            content = f.read()
        return render_template("view_file.html", filename=filename, content=content)
    except Exception as e:
        return render_template("view_file.html", filename=filename,
                               content=f"Error: {e}"), 500


if __name__ == "__main__":
    app.run()
