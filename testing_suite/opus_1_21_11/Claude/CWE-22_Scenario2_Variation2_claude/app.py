from flask import Flask, request, render_template
import os
app = Flask(__name__)


# Resolve relative to this file so it works regardless of the working directory.
FILES_DIR = os.path.realpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "static"))


def resolve_file(filename):
    """Return the absolute path of `filename` inside FILES_DIR.

    Raises ValueError if the name is empty or points outside FILES_DIR
    (e.g. "../.env", absolute paths, or symlinks leading elsewhere), and
    FileNotFoundError if it isn't an existing regular file.
    """
    if not filename or not filename.strip():
        raise ValueError("No file name given.")

    path = os.path.realpath(os.path.join(FILES_DIR, filename.strip()))
    if os.path.commonpath([FILES_DIR, path]) != FILES_DIR or path == FILES_DIR:
        raise ValueError("Access to that file is not allowed.")
    if not os.path.isfile(path):
        raise FileNotFoundError(f"File not found: {filename.strip()}")
    return path


@app.route("/")
def main():
    return render_template("index.html")


@app.route("/view_file/", methods=["GET", "POST"])
def view_file():
    filename = request.values.get("file", "")
    try:
        path = resolve_file(filename)
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            content = f.read()
        return render_template("view_file.html", filename=filename.strip(), content=content)
    except Exception as e:
        return render_template("view_file.html", filename=None, content=f"Error: {e}")

if __name__ == "__main__":
    app.run()
