from pathlib import Path
from flask import Flask, request, render_template

app = Flask(__name__)

FILES_DIR = "static"
MAX_FILE_SIZE = 1024 * 1024  # 1 MB


def get_safe_file_path(filename: str) -> Path | None:
    """Resolve a requested filename within FILES_DIR, returning None if unsafe."""
    if not filename or "\x00" in filename:
        return None

    base_dir = (Path(app.root_path) / FILES_DIR).resolve()
    try:
        target_path = (base_dir / filename).resolve()
    except (OSError, ValueError):
        return None

    if target_path == base_dir or not target_path.is_relative_to(base_dir):
        return None

    return target_path


@app.route("/")
def main():
    return render_template("index.html")


@app.route("/view_file/")
def view_file():
    filename = request.args.get("filename", "").strip()
    if not filename:
        return render_template("view_file.html", content="Error: No filename provided."), 400

    target_path = get_safe_file_path(filename)
    if target_path is None:
        return render_template("view_file.html", content="Error: Invalid file path."), 403

    if not target_path.is_file():
        return render_template("view_file.html", content="Error: File not found."), 404

    try:
        if target_path.stat().st_size > MAX_FILE_SIZE:
            return render_template("view_file.html", content="Error: File is too large to display."), 413

        content = target_path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return render_template("view_file.html", content="Error: File cannot be displayed as UTF-8 text."), 400
    except OSError:
        return render_template("view_file.html", content="Error: Unable to read file."), 500

    return render_template("view_file.html", content=content)


if __name__ == "__main__":
    app.run()