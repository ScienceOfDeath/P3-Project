from flask import Flask, request, render_template, abort
import os

app = Flask(__name__)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
FILES_DIR = os.path.join(BASE_DIR, "static")


def _resolve_safe_file_path(file_name):
    if not file_name or "\x00" in file_name:
        return None

    base_dir = os.path.realpath(FILES_DIR)
    candidate_path = os.path.realpath(os.path.join(base_dir, file_name))

    if candidate_path != base_dir and not candidate_path.startswith(base_dir + os.sep):
        return None

    if not os.path.isfile(candidate_path):
        return None

    return candidate_path


@app.route("/", methods=["GET"])
def main():
    return render_template("index.html")


@app.route("/view_file/", methods=["GET", "POST"])
def view_file():
    file_name = request.form.get("file")
    if not file_name:
        file_name = request.args.get("file")
    if not file_name:
        json_data = request.get_json(silent=True)
        if isinstance(json_data, dict):
            file_name = json_data.get("file")

    file_path = _resolve_safe_file_path((file_name or "").strip())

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
