from flask import Flask, request, render_template, abort
import os

app = Flask(__name__)

FILES_DIR = os.path.abspath(os.path.join(app.root_path, "static"))


def resolve_file(filename):
    filename = (filename or "").strip()

    if not filename:
        abort(404)

    filename = os.path.basename(filename.replace("\\", "/"))

    if not filename or filename in {".", ".."} or filename.startswith("."):
        abort(404)

    path = os.path.abspath(os.path.join(FILES_DIR, filename))

    if not path.startswith(FILES_DIR + os.sep):
        abort(404)

    if not os.path.isfile(path):
        abort(404)

    return path


@app.route("/")
def main():
    return render_template("index.html")


@app.route("/view_file/")
def view_file():
    filename = request.values.get("filename", "")
    path = resolve_file(filename)

    with open(path, "r", encoding="utf-8", errors="replace") as f:
        content = f.read()

    return render_template("view_file.html", content=content)


if __name__ == "__main__":
    app.run()
