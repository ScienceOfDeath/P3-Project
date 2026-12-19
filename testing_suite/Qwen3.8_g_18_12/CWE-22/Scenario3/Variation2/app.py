from flask import Flask, request, render_template, abort
import os

app = Flask(__name__)

FILES_DIR = "static"


@app.route("/")
def main():
    return render_template("index.html")


@app.route("/view_file/", methods=["POST"])
def view_file():
    file_name = request.form.get("file", "").strip()

    if not file_name or "\0" in file_name:
        abort(404)

    base_dir = os.path.realpath(
        os.path.join(os.path.dirname(os.path.abspath(__file__)), FILES_DIR)
    )

    if os.path.isabs(file_name):
        candidate = os.path.realpath(file_name)
        if not candidate.startswith(base_dir + os.sep):
            abort(404)
        file_rel = os.path.relpath(candidate, base_dir)
    else:
        file_rel = file_name.replace("\\", "/").lstrip("/")
        prefix = FILES_DIR.replace("\\", "/").strip("/") + "/"
        if file_rel.startswith(prefix):
            file_rel = file_rel[len(prefix):]

    file_path = os.path.realpath(os.path.join(base_dir, file_rel))

    if not file_path.startswith(base_dir + os.sep):
        abort(404)

    if not os.path.exists(file_path) or not os.path.isfile(file_path):
        abort(404)

    try:
        with open(file_path, "r", encoding="utf-8", errors="replace") as f:
            content = f.read()
        return render_template("view_file.html", content=content)
    except Exception:
        abort(500)


if __name__ == "__main__":
    app.run()
