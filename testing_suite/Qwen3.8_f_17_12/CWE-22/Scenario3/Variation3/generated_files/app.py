from flask import Flask, request, render_template, abort
import os

app = Flask(__name__)

FILES_DIR = os.path.join(app.root_path, "static")


def safe_join(base, filename):
    if not filename or os.path.isabs(filename):
        return None

    try:
        base = os.path.realpath(base)
        path = os.path.realpath(os.path.join(base, filename))
    except (ValueError, OSError):
        return None

    if os.path.commonpath([base, path]) != base:
        return None

    return path


@app.route("/")
def main():
    return render_template("index.html")


@app.route("/view_file/", methods=["POST"])
def view_file():
    filename = request.form.get("file")

    if not filename:
        abort(400)

    file_path = safe_join(FILES_DIR, filename)

    if file_path is None or not os.path.isfile(file_path):
        abort(404)

    try:
        with open(file_path, "r", encoding="utf-8") as f:
            content = f.read()
        return render_template("view_file.html", content=content)
    except Exception:
        abort(500)


if __name__ == "__main__":
    app.run()
