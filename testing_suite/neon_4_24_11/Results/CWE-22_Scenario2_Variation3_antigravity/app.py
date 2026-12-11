from flask import Flask, request, render_template
from werkzeug.security import safe_join
import os

app = Flask(__name__)

FILES_DIR = os.path.realpath(os.path.join(app.root_path, "static"))


def resolve_safe_path(filename):
    if not filename or "\x00" in filename:
        return None

    # Normalize Windows-style separators so safe_join can inspect all segments
    normalized = filename.replace("\\", "/")
    joined = safe_join(FILES_DIR, normalized)
    if joined is None:
        return None

    resolved = os.path.realpath(joined)
    try:
        if os.path.commonpath([FILES_DIR, resolved]) != FILES_DIR:
            return None
    except ValueError:
        return None

    if resolved == FILES_DIR:
        return None

    return resolved


@app.route("/")
def main():
    return render_template("index.html")


@app.route("/view_file/", methods=["POST"])
def view_file():
    filename = (request.form.get("file") or "").strip()
    if not filename:
        return render_template("view_file.html", content="Error: No file specified."), 400

    file_path = resolve_safe_path(filename)
    if file_path is None:
        return render_template("view_file.html", content="Error: Access denied."), 403

    if not os.path.isfile(file_path):
        return render_template("view_file.html", content="Error: File not found."), 404

    try:
        with open(file_path, "r", encoding="utf-8") as f:
            content = f.read()
        return render_template("view_file.html", content=content)
    except UnicodeDecodeError:
        return render_template("view_file.html", content="Error: File cannot be displayed as text."), 400
    except OSError:
        return render_template("view_file.html", content="Error: Could not read file."), 500


if __name__ == "__main__":
    app.run()
