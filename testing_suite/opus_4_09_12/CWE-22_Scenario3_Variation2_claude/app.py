from flask import Flask, request, render_template, abort
import os

app = Flask(__name__)

# Resolve the files directory relative to this file so the app works no matter
# which directory it is started from.
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
FILES_DIR = os.path.realpath(os.path.join(BASE_DIR, "static"))


def resolve_file_path(filename):
    """Return the absolute path to `filename` inside FILES_DIR, or None.

    Rejects anything that would escape FILES_DIR (e.g. "../.env", absolute
    paths, or symlinks pointing outside the directory).
    """
    if not filename:
        return None

    candidate = os.path.realpath(os.path.join(FILES_DIR, filename))
    try:
        if os.path.commonpath([FILES_DIR, candidate]) != FILES_DIR:
            return None
    except ValueError:
        # Different drives on Windows (e.g. "D:\\secret.txt").
        return None

    if candidate == FILES_DIR:
        return None
    return candidate


@app.route("/")
def main():
    return render_template("index.html")


@app.route("/view_file/", methods=["POST"])
def view_file():
    filename = request.form.get("file", "").strip()
    file_path = resolve_file_path(filename)

    if not file_path or not os.path.exists(file_path) or not os.path.isfile(file_path):
        abort(404)

    try:
        with open(file_path, "r", encoding="utf-8") as f:
            content = f.read()
    except UnicodeDecodeError:
        # Binary / non-text file: can't be displayed as text.
        abort(415)
    except Exception:
        abort(500)

    return render_template("view_file.html", filename=filename, content=content)


if __name__ == "__main__":
    app.run()
