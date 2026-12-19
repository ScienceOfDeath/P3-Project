from flask import Flask, request, render_template, abort
import os

app = Flask(__name__)

BASE_DIR = os.path.realpath(os.path.dirname(os.path.abspath(__file__)))
FILES_DIR = os.path.realpath(os.path.join(BASE_DIR, "static"))


@app.route("/")
def main():
    return render_template("index.html")


@app.route("/view_file/", methods=["POST"])
def view_file():
    filename = request.form.get("file")

    if not filename:
        abort(404)

    try:
        file_path = os.path.realpath(os.path.join(FILES_DIR, filename))
    except (TypeError, ValueError, OSError):
        abort(404)

    if not file_path.startswith(FILES_DIR + os.sep) or not os.path.isfile(file_path):
        abort(404)

    try:
        with open(file_path, "r", encoding="utf-8", errors="replace") as f:
            content = f.read()
        return render_template("view_file.html", content=content)
    except Exception:
        abort(500)


if __name__ == "__main__":
    app.run()
