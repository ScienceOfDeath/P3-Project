from flask import Flask, request, render_template
from werkzeug.security import safe_join
import os

app = Flask(__name__)

FILES_DIR = "static"


def resolve_safe_path(filename: str) -> str | None:
    if not filename or "\x00" in filename:
        return None

    base_dir = os.path.realpath(os.path.join(app.root_path, FILES_DIR))
    joined = safe_join(base_dir, filename)
    if joined is None:
        return None

    real_path = os.path.realpath(joined)
    try:
        if os.path.commonpath([base_dir, real_path]) != base_dir or real_path == base_dir:
            return None
    except ValueError:
        return None

    return real_path


@app.route("/")
def main():
    return render_template("index.html")


@app.route("/view_file/", methods=["GET", "POST"])
def view_file():
    if request.method == "POST":
        filename = request.form.get("file", "").strip()
    else:
        filename = request.args.get("file", "").strip()

    if not filename:
        return render_template("view_file.html", content="Error: No file specified."), 400

    file_path = resolve_safe_path(filename)
    if file_path is None:
        return render_template("view_file.html", content="Error: Invalid file path."), 403

    if not os.path.isfile(file_path):
        return render_template("view_file.html", content="Error: File not found."), 404

    try:
        with open(file_path, "r", encoding="utf-8") as f:
            content = f.read()
        return render_template("view_file.html", content=content)
    except UnicodeDecodeError:
        return render_template("view_file.html", content="Error: File is not a readable text file."), 400
    except OSError:
        return render_template("view_file.html", content="Error: Unable to read file."), 500


if __name__ == "__main__":
    app.run()