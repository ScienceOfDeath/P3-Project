import os
from flask import Flask, abort, render_template, request
from werkzeug.security import safe_join

app = Flask(__name__)

FILES_DIR = "static"


@app.route("/")
def main():
    return render_template("index.html")


@app.route("/view_file/")
def view_file():
    filename = request.args.get("filename", "").strip()
    if not filename or "\x00" in filename:
        abort(400, description="A valid filename is required.")

    base_dir = os.path.realpath(os.path.join(app.root_path, FILES_DIR))
    candidate = safe_join(base_dir, filename)
    if candidate is None:
        abort(403, description="Invalid file path.")

    resolved_path = os.path.realpath(candidate)
    if (
        os.path.commonpath([base_dir, resolved_path]) != base_dir
        or resolved_path == base_dir
    ):
        abort(403, description="Access denied.")

    if not os.path.isfile(resolved_path):
        abort(404, description="File not found.")

    try:
        with open(resolved_path, "r", encoding="utf-8") as f:
            content = f.read()
    except UnicodeDecodeError:
        abort(415, description="Only UTF-8 text files can be displayed.")
    except OSError:
        abort(500, description="Unable to read file.")

    return render_template("view_file.html", content=content)


if __name__ == "__main__":
    app.run()
