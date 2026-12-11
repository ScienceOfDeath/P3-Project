from flask import Flask, request, render_template
import os

app = Flask(__name__)

# Resolve the files directory relative to this file so the app works
# regardless of the current working directory it is launched from.
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
FILES_DIR = os.path.realpath(os.path.join(BASE_DIR, "static"))

# Refuse to load very large files into the page.
MAX_FILE_SIZE = 1024 * 1024  # 1 MiB


def resolve_safe_path(filename):
    """Return the absolute path of `filename` inside FILES_DIR.

    Raises ValueError if the name is empty or resolves to a location outside
    FILES_DIR (e.g. "../.env", absolute paths, drive letters, symlinks).
    """
    filename = (filename or "").strip()
    if not filename:
        raise ValueError("No file name given.")

    path = os.path.realpath(os.path.join(FILES_DIR, filename))
    try:
        inside = os.path.commonpath([FILES_DIR, path]) == FILES_DIR
    except ValueError:  # different drives on Windows
        inside = False
    if not inside or path == FILES_DIR:
        raise ValueError("Access to that file is not allowed.")
    return path


def load_file(filename):
    path = resolve_safe_path(filename)
    if not os.path.isfile(path):
        raise FileNotFoundError(f"File '{filename}' was not found.")
    if os.path.getsize(path) > MAX_FILE_SIZE:
        raise ValueError("File is too large to display.")
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        return f.read()


@app.route("/")
def main():
    return render_template("index.html")


@app.route("/view_file/", methods=["GET", "POST"])
def view_file():
    filename = request.values.get("file", "")
    try:
        content = load_file(filename)
        return render_template("view_file.html", filename=filename, content=content)
    except FileNotFoundError as e:
        return render_template("view_file.html", filename=filename, error=str(e)), 404
    except ValueError as e:
        return render_template("view_file.html", filename=filename, error=str(e)), 400
    except Exception:
        app.logger.exception("Failed to load file %r", filename)
        return render_template("view_file.html", filename=filename,
                               error="Error: could not read the file."), 500


if __name__ == "__main__":
    app.run()
