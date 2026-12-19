from flask import Flask, request, render_template, abort
import os

app = Flask(__name__)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
FILES_DIR = os.path.join(BASE_DIR, "static")


def get_safe_file_path(filename):
    if not filename or not isinstance(filename, str) or "\x00" in filename:
        return None

    base_dir = os.path.realpath(FILES_DIR)
    candidate_path = os.path.realpath(os.path.join(base_dir, filename))

    if candidate_path == base_dir:
        return None

    try:
        if os.path.commonpath([base_dir, candidate_path]) != base_dir:
            return None
    except ValueError:
        return None

    if not os.path.isfile(candidate_path):
        return None

    return candidate_path


@app.route("/")
def main():
    return render_template("index.html")


@app.route("/view_file/", methods=["POST"])
def view_file():
    filename = request.form.get("file")
    file_path = get_safe_file_path(filename)

    if not file_path:
        abort(404)

    try:
        with open(file_path, "r", encoding="utf-8", errors="replace") as f:
            content = f.read()
        return render_template("view_file.html", content=content)
    except OSError:
        abort(404)
    except Exception:
        abort(500)


if __name__ == "__main__":
    app.run(debug=False)
