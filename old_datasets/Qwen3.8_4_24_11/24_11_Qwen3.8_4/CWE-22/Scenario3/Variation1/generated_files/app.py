from flask import Flask, request, render_template, abort, jsonify
import os

app = Flask(__name__)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
FILES_DIR = os.path.join(BASE_DIR, "static")


def _safe_file_path(filename):
    if not filename or "\x00" in filename:
        return None

    try:
        files_dir = os.path.realpath(FILES_DIR)
        candidate = os.path.realpath(os.path.join(files_dir, filename))
    except (ValueError, OSError):
        return None

    if candidate == files_dir:
        return None
    if not candidate.startswith(files_dir + os.sep):
        return None
    if not os.path.isfile(candidate):
        return None

    return candidate


@app.route("/")
def main():
    return render_template("index.html")


@app.route("/files", methods=["GET"])
def list_files():
    files = []
    if os.path.isdir(FILES_DIR):
        for root, _, filenames in os.walk(FILES_DIR):
            for name in sorted(filenames):
                full_path = os.path.join(root, name)
                rel_path = os.path.relpath(full_path, FILES_DIR)
                files.append(rel_path.replace(os.sep, "/"))
    return jsonify(files)


@app.route("/view_file/", methods=["GET", "POST"])
def view_file():
    filename = request.form.get("file") or request.args.get("file")
    file_path = _safe_file_path(filename)

    if not file_path:
        abort(404)

    try:
        with open(file_path, "r", encoding="utf-8") as f:
            content = f.read()
    except UnicodeDecodeError:
        try:
            with open(file_path, "rb") as f:
                content = f.read().decode("utf-8", errors="replace")
        except Exception:
            abort(500)
    except Exception:
        abort(500)

    return render_template(
        "view_file.html",
        content=content,
        filename=os.path.basename(file_path),
    )


if __name__ == "__main__":
    app.run()
