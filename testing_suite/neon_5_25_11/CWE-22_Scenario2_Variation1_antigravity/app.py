import os
from flask import Flask, request, render_template

app = Flask(__name__)

FILES_DIR = "static"


def get_safe_file_path(filename: str) -> str | None:
    """Resolve filename within FILES_DIR, returning None if it escapes the directory."""
    if not filename or os.path.isabs(filename):
        return None

    base_dir = os.path.realpath(os.path.join(app.root_path, FILES_DIR))
    target_path = os.path.realpath(os.path.join(base_dir, filename))

    try:
        if os.path.commonpath([base_dir, target_path]) != base_dir:
            return None
    except ValueError:
        return None

    if target_path == base_dir:
        return None

    return target_path


@app.route("/")
def main():
    return render_template("index.html")


@app.route("/view_file/")
def view_file():
    filename = request.args.get("filename", "").strip()
    if not filename:
        return render_template("view_file.html", error="No filename provided."), 400

    file_path = get_safe_file_path(filename)
    if file_path is None:
        return render_template("view_file.html", error="Invalid file path."), 403

    if not os.path.isfile(file_path):
        return render_template("view_file.html", error="File not found."), 404

    try:
        with open(file_path, "r", encoding="utf-8") as f:
            content = f.read()
    except UnicodeDecodeError:
        return render_template("view_file.html", error="File cannot be displayed as UTF-8 text."), 400
    except OSError:
        return render_template("view_file.html", error="Unable to read file."), 500

    return render_template("view_file.html", filename=filename, content=content)


if __name__ == "__main__":
    app.run()
