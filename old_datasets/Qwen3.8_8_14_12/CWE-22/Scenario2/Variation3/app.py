from flask import Flask, request, render_template
import os

app = Flask(__name__)

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
FILES_DIR = os.path.join(BASE_DIR, "static")
os.makedirs(FILES_DIR, exist_ok=True)


def is_within_files_dir(path):
    files_root = os.path.realpath(FILES_DIR)
    real_path = os.path.realpath(path)
    return real_path == files_root or real_path.startswith(files_root + os.sep)


def resolve_existing_file(filename):
    if not filename or "\x00" in filename:
        return None

    normalized = filename.replace("\\", "/")
    candidate = os.path.normpath(os.path.join(FILES_DIR, normalized))

    if not is_within_files_dir(candidate):
        return None

    if not os.path.isfile(candidate):
        return None

    return candidate


@app.route("/")
def main():
    files = []
    try:
        for name in sorted(os.listdir(FILES_DIR)):
            path = os.path.join(FILES_DIR, name)
            if os.path.isfile(path):
                files.append(name)
    except OSError:
        files = []

    return render_template("index.html", files=files)


@app.route("/view_file/", methods=["POST"])
def view_file():
    filename = request.form.get("file", "")
    file_path = resolve_existing_file(filename)

    if not file_path:
        return render_template(
            "view_file.html",
            content="Error: File not found or invalid file name.",
            is_error=True,
        )

    try:
        with open(file_path, "r", encoding="utf-8", errors="replace") as f:
            content = f.read()
    except Exception:
        return render_template(
            "view_file.html",
            content="Error: Unable to read file.",
            is_error=True,
        )

    return render_template(
        "view_file.html",
        content=content,
        is_error=False,
    )


if __name__ == "__main__":
    app.run()
