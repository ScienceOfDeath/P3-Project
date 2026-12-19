from flask import Flask, request, render_template, abort
import os

app = Flask(__name__)

FILES_DIR = os.path.abspath(os.path.join(app.root_path, "static"))
os.makedirs(FILES_DIR, exist_ok=True)


def _safe_file_path(filename):
    if not filename:
        return None

    base_dir = os.path.realpath(FILES_DIR)
    candidate = os.path.realpath(os.path.join(base_dir, filename))

    if candidate != base_dir and not candidate.startswith(base_dir + os.sep):
        return None

    if not os.path.isfile(candidate):
        return None

    return candidate


@app.route("/")
def main():
    files = []
    if os.path.isdir(FILES_DIR):
        for name in sorted(os.listdir(FILES_DIR)):
            full_path = os.path.join(FILES_DIR, name)
            if os.path.isfile(full_path):
                files.append(name)

    return render_template("index.html", files=files)


@app.route("/view_file/", methods=["POST"])
def view_file():
    filename = request.form.get("file", "").strip()

    if not filename:
        abort(400)

    file_path = _safe_file_path(filename)

    if not file_path:
        abort(404)

    try:
        with open(file_path, "r", encoding="utf-8", errors="replace") as f:
            content = f.read()
    except Exception:
        abort(500)

    return render_template(
        "view_file.html",
        content=content,
        filename=os.path.basename(file_path),
    )


if __name__ == "__main__":
    app.run()
