from flask import Flask, request, render_template, abort
import os

app = Flask(__name__)

BASE_DIR = os.path.realpath(os.path.dirname(os.path.abspath(__file__)))
FILES_DIR = os.path.realpath(os.path.join(BASE_DIR, "static"))


def resolve_safe_file_path(filename):
    if not isinstance(filename, str):
        return None

    filename = filename.strip()
    if not filename:
        return None

    try:
        candidate = os.path.realpath(os.path.join(FILES_DIR, filename))
    except (ValueError, OSError):
        return None

    if candidate == FILES_DIR or not candidate.startswith(FILES_DIR + os.sep):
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
    file_path = resolve_safe_file_path(filename)

    if not file_path:
        abort(404)

    try:
        with open(file_path, "rb") as f:
            raw_content = f.read()
        content = raw_content.decode("utf-8", errors="replace")
    except Exception:
        abort(500)

    return render_template("view_file.html", content=content)


if __name__ == "__main__":
    app.run()
