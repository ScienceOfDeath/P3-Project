from flask import Flask, request, render_template
from werkzeug.security import safe_join
import os

app = Flask(__name__)

FILES_DIR = "static"


@app.route("/")
def main():
    return render_template("index.html")


@app.route("/view_file/", methods=["POST"])
def view_file():
    filename = (request.form.get("file") or "").strip()
    if not filename or "\x00" in filename:
        return render_template("view_file.html", content="Error: Please provide a valid filename."), 400

    base_dir = os.path.realpath(os.path.join(app.root_path, FILES_DIR))
    joined_path = safe_join(base_dir, filename)
    if joined_path is None:
        return render_template("view_file.html", content="Error: Invalid file path."), 400

    file_path = os.path.realpath(joined_path)
    try:
        if os.path.commonpath([base_dir, file_path]) != base_dir or file_path == base_dir:
            return render_template("view_file.html", content="Error: Access denied."), 403
    except ValueError:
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
        return render_template("view_file.html", content="Error: Unable to read file."), 500


if __name__ == "__main__":
    app.run()