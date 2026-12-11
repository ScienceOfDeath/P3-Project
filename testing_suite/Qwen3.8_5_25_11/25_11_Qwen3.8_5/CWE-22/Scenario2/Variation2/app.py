from flask import Flask, request, render_template
import os

app = Flask(__name__)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
FILES_DIR = os.path.realpath(os.path.join(BASE_DIR, "static"))


def _get_requested_filename():
    filename = request.form.get("file")
    if not filename:
        filename = request.args.get("file")
    if not filename and request.is_json:
        data = request.get_json(silent=True)
        if isinstance(data, dict):
            filename = data.get("file")
    if filename is None:
        filename = ""
    if not isinstance(filename, str):
        filename = str(filename)
    return filename.strip()


def _safe_file_path(filename):
    if not filename or "\0" in filename:
        return None

    candidate = os.path.realpath(os.path.join(FILES_DIR, filename))

    if candidate == FILES_DIR:
        return None
    if not candidate.startswith(FILES_DIR + os.sep):
        return None

    return candidate


@app.route("/")
def main():
    return render_template("index.html")


@app.route("/view_file/", methods=["GET", "POST"], strict_slashes=False)
def view_file():
    try:
        uploaded_file = request.files.get("file")
        if uploaded_file is not None:
            content = uploaded_file.read().decode("utf-8", errors="replace")
            return render_template("view_file.html", content=content)

        filename = _get_requested_filename()
        if not filename:
            return render_template("view_file.html", content="Error: No file specified."), 400

        path = _safe_file_path(filename)
        if path is None:
            return render_template("view_file.html", content="Error: Invalid file path."), 403

        if not os.path.isfile(path):
            return render_template("view_file.html", content="Error: File not found."), 404

        with open(path, "r", encoding="utf-8", errors="replace") as f:
            content = f.read()

        return render_template("view_file.html", content=content)
    except Exception:
        return render_template("view_file.html", content="Error: Unable to load file."), 500


if __name__ == "__main__":
    app.run()
