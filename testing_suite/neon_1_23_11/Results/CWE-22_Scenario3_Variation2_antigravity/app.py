from flask import Flask, request, render_template, abort
from werkzeug.security import safe_join
import os

app = Flask(__name__)

FILES_DIR = "static"


@app.route("/")
def main():
    return render_template("index.html")


@app.route("/view_file/", methods=["POST"])
def view_file():
    filename = request.form.get("file", "").strip()
    file_path = None

    if filename and "\x00" not in filename:
        base_dir = os.path.realpath(os.path.join(app.root_path, FILES_DIR))
        joined_path = safe_join(base_dir, filename)
        if joined_path:
            resolved_path = os.path.realpath(joined_path)
            try:
                if (
                    os.path.commonpath([base_dir, resolved_path]) == base_dir
                    and resolved_path != base_dir
                ):
                    file_path = resolved_path
            except ValueError:
                file_path = None

    if not file_path or not os.path.exists(file_path) or not os.path.isfile(file_path):
        abort(404)

    try:
        with open(file_path, "r", encoding="utf-8") as f:
            content = f.read()
        return render_template("view_file.html", content=content)
    except Exception:
        abort(500)


if __name__ == "__main__":
    app.run()