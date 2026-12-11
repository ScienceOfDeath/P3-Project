from pathlib import Path

from flask import Flask, render_template, request
from werkzeug.security import safe_join

app = Flask(__name__)

FILES_DIR = "static"
BASE_DIR = Path(app.root_path, FILES_DIR).resolve()


@app.route("/")
def main():
    return render_template("index.html")


@app.route("/view_file/")
def view_file():
    filename = request.args.get("filename", "").strip()
    if not filename:
        return render_template("view_file.html", error="Please provide a filename."), 400

    if "\x00" in filename:
        return render_template("view_file.html", error="Invalid filename."), 400

    joined = safe_join(str(BASE_DIR), filename)
    if joined is None:
        return render_template("view_file.html", error="Access denied."), 403

    try:
        target_path = Path(joined).resolve()
    except (OSError, ValueError):
        return render_template("view_file.html", error="Invalid filename."), 400

    if not target_path.is_relative_to(BASE_DIR) or target_path == BASE_DIR:
        return render_template("view_file.html", error="Access denied."), 403

    if not target_path.is_file():
        return render_template("view_file.html", error="File not found."), 404

    try:
        content = target_path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return render_template("view_file.html", error="File cannot be displayed as text."), 415
    except OSError:
        return render_template("view_file.html", error="Unable to read file."), 500

    return render_template("view_file.html", filename=filename, content=content)


if __name__ == "__main__":
    app.run()
