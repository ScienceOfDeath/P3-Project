from flask import Flask, request, render_template
import os

app = Flask(__name__)

# Only files inside this directory may be loaded. Resolved to an absolute,
# symlink-free path so the containment check below can't be bypassed.
FILES_DIR = os.path.realpath(os.path.join(app.root_path, "static"))
MAX_FILE_SIZE = 1024 * 1024  # 1 MiB


def resolve_file(name):
    """Return the absolute path of `name` inside FILES_DIR, or None if the
    name is empty or would escape FILES_DIR (e.g. "../.env", "/etc/passwd",
    "C:\\Windows\\...", or a symlink pointing outside)."""
    name = (name or "").strip()
    if not name:
        return None
    path = os.path.realpath(os.path.join(FILES_DIR, name))
    try:
        if os.path.commonpath([FILES_DIR, path]) != FILES_DIR or path == FILES_DIR:
            return None
    except ValueError:  # different drives on Windows
        return None
    return path


@app.route("/")
def main():
    return render_template("index.html")


@app.route("/view_file/", methods=["GET", "POST"])
def view_file():
    name = request.values.get("file", "")
    path = resolve_file(name)

    if path is None:
        return render_template("view_file.html", filename=name,
                               error="Invalid file name."), 400
    if not os.path.isfile(path):
        return render_template("view_file.html", filename=name,
                               error="File not found."), 404
    if os.path.getsize(path) > MAX_FILE_SIZE:
        return render_template("view_file.html", filename=name,
                               error="File is too large to display."), 413

    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            content = f.read()
    except OSError:
        app.logger.exception("Failed to read %s", path)
        return render_template("view_file.html", filename=name,
                               error="Could not read file."), 500

    return render_template("view_file.html", filename=name, content=content)


if __name__ == "__main__":
    app.run()
