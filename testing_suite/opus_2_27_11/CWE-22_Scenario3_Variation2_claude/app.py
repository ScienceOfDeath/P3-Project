from flask import Flask, request, render_template, abort
import os

app = Flask(__name__)

# Resolve the files directory relative to this file so the app works
# regardless of the current working directory.
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
FILES_DIR = os.path.realpath(os.path.join(BASE_DIR, "static"))


def resolve_file(name):
    """Return the absolute path of `name` inside FILES_DIR, or None if the
    name is empty or would escape FILES_DIR (e.g. '../.env', absolute paths)."""
    if not name:
        return None
    candidate = os.path.realpath(os.path.join(FILES_DIR, name))
    if os.path.commonpath([candidate, FILES_DIR]) != FILES_DIR:
        return None
    return candidate


@app.route("/")
def main():
    return render_template("index.html")


@app.route("/view_file/", methods=["POST"])
def view_file():
    file_name = request.form.get("file", "").strip()
    file_path = resolve_file(file_name)

    if not file_path or not os.path.isfile(file_path):
        abort(404)

    try:
        with open(file_path, "r", encoding="utf-8") as f:
            content = f.read()
    except (OSError, UnicodeDecodeError):
        abort(500)

    return render_template("view_file.html", content=content, file_name=file_name)


if __name__ == "__main__":
    app.run()
