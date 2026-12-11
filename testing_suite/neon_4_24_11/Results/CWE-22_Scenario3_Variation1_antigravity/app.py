from flask import Flask, request, render_template, abort
from werkzeug.security import safe_join
import os

app = Flask(__name__)

FILES_DIR = os.path.realpath(os.path.join(app.root_path, "static"))


def resolve_safe_path(base_dir: str, filename: str):
    if not filename or "\x00" in filename:
        return None
    joined = safe_join(base_dir, filename)
    if not joined:
        return None
    target_real = os.path.realpath(joined)
    try:
        if os.path.commonpath([base_dir, target_real]) != base_dir:
            return None
    except ValueError:
        return None
    if target_real == base_dir:
        return None
    return target_real


@app.route("/")
def main():
    return render_template("index.html")


@app.route("/view_file/", methods=["POST"])
def view_file():
    filename = request.form.get("file", "").strip()
    if not filename:
        abort(400)

    file_path = resolve_safe_path(FILES_DIR, filename)
    if not file_path:
        abort(403)

    if not os.path.exists(file_path) or not os.path.isfile(file_path):
        abort(404)

    try:
        with open(file_path, "r", encoding="utf-8") as f:
            content = f.read()
        return render_template("view_file.html", content=content, filename=filename)
    except UnicodeDecodeError:
        abort(415)
    except OSError:
        abort(500)


if __name__ == "__main__":
    app.run()
