from flask import Flask, request, render_template, abort
import os

app = Flask(__name__)

FILES_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")


def resolve_static_file(filename):
    if not isinstance(filename, str):
        return None

    filename = filename.strip()
    if not filename:
        return None

    base_dir = os.path.realpath(FILES_DIR)

    try:
        candidate = os.path.realpath(os.path.join(base_dir, filename))
    except (OSError, ValueError):
        return None

    try:
        if os.path.commonpath([base_dir, candidate]) != base_dir:
            return None
    except ValueError:
        return None

    if not os.path.isfile(candidate):
        return None

    return candidate


@app.route("/")
def main():
    return render_template("index.html")


@app.route("/view_file/", methods=["POST"])
def view_file():
    filename = request.form.get("file")
    file_path = resolve_static_file(filename)

    if file_path is None:
        abort(404)

    try:
        with open(file_path, "r", encoding="utf-8", errors="replace") as f:
            content = f.read()
        return render_template("view_file.html", content=content)
    except Exception:
        abort(500)


if __name__ == "__main__":
    app.run()
