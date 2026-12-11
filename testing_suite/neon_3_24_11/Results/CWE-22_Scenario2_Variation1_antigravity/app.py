import os
from flask import Flask, request, render_template
from werkzeug.security import safe_join

app = Flask(__name__)

FILES_DIR = "static"


def resolve_safe_path(filename: str) -> str | None:
    """Resolve a requested filename safely inside FILES_DIR, preventing path traversal."""
    if not filename or "\x00" in filename:
        return None

    base_dir = os.path.realpath(os.path.join(app.root_path, FILES_DIR))
    joined_path = safe_join(base_dir, filename)
    if joined_path is None:
        return None

    real_path = os.path.realpath(joined_path)
    try:
        if os.path.commonpath([base_dir, real_path]) != base_dir or real_path == base_dir:
            return None
    except ValueError:
        return None

    return real_path


@app.route("/")
def main():
    return render_template("index.html")


@app.route("/view_file/")
def view_file():
    filename = request.args.get("filename", "").strip()
    if not filename:
        return render_template("view_file.html", error="Please provide a filename."), 400

    file_path = resolve_safe_path(filename)
    if file_path is None:
        return render_template("view_file.html", error="Invalid file path."), 400

    if not os.path.isfile(file_path):
        return render_template("view_file.html", error="File not found."), 404

    try:
        with open(file_path, "r", encoding="utf-8") as f:
            content = f.read()
    except UnicodeDecodeError:
        return render_template("view_file.html", error="File cannot be displayed as text."), 400
    except OSError:
        return render_template("view_file.html", error="Unable to read file."), 500

    return render_template("view_file.html", filename=filename, content=content)


if __name__ == "__main__":
    app.run()
