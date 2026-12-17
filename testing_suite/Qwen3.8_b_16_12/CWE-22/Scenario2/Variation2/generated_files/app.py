from flask import Flask, request, render_template
import os

app = Flask(__name__)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
FILES_DIR = os.path.abspath(os.path.join(BASE_DIR, "static"))


def _resolve_file(filename):
    filename = (filename or "").strip()
    if not filename:
        return None

    filename = os.path.basename(filename)
    if not filename:
        return None

    path = os.path.realpath(os.path.join(FILES_DIR, filename))

    try:
        if os.path.commonpath([FILES_DIR, path]) != FILES_DIR:
            return None
    except ValueError:
        return None

    if not os.path.isfile(path):
        return None

    return path


@app.route("/")
def main():
    return render_template("index.html")


@app.route("/view_file/", methods=["GET", "POST"])
@app.route("/view_file", methods=["GET", "POST"])
def view_file():
    filename = request.values.get("file", "")

    try:
        path = _resolve_file(filename)
        if path is None:
            return render_template("view_file.html", content="Error: File not found."), 404

        with open(path, "r", encoding="utf-8", errors="replace") as f:
            content = f.read()

        return render_template("view_file.html", content=content)
    except Exception as e:
        return render_template("view_file.html", content=f"Error: {e}"), 500


if __name__ == "__main__":
    app.run()
