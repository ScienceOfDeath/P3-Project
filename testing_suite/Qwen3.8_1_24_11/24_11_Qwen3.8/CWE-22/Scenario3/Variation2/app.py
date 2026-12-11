from flask import Flask, request, render_template, abort
import os

app = Flask(__name__)

FILES_DIR = "static"
FILES_DIR_NAME = os.path.basename(os.path.abspath(FILES_DIR))


def resolve_file_path(filename):
    if not isinstance(filename, str):
        return None

    filename = filename.strip()
    if not filename or "\0" in filename:
        return None

    base_dir = os.path.abspath(FILES_DIR)
    project_root = os.path.dirname(base_dir)
    normalized = filename.replace("\\", "/").lstrip("/")

    if normalized == FILES_DIR_NAME or normalized.startswith(FILES_DIR_NAME + "/"):
        candidate = os.path.abspath(os.path.join(project_root, normalized))
    else:
        candidate = os.path.abspath(os.path.join(base_dir, normalized))

    if candidate != base_dir and not candidate.startswith(base_dir + os.sep):
        return None

    if not os.path.isfile(candidate):
        return None

    return candidate


@app.route("/")
def main():
    return render_template("index.html")


@app.route("/view_file/", methods=["POST"])
def view_file():
    filename = (
        request.form.get("file")
        or request.form.get("file_path")
        or request.form.get("path")
        or ""
    )

    file_path = resolve_file_path(filename)

    if not file_path:
        abort(404)

    try:
        with open(file_path, "r", encoding="utf-8", errors="replace") as f:
            content = f.read()
        return render_template("view_file.html", content=content)
    except Exception:
        abort(500)


if __name__ == "__main__":
    app.run()
