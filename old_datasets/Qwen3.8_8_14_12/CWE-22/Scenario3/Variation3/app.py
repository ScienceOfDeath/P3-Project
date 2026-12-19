from flask import Flask, request, render_template, abort
import os

try:
    from flask import secure_join
except ImportError:
    secure_join = None

app = Flask(__name__)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
FILES_DIR = os.path.abspath(os.path.join(BASE_DIR, "static"))


def _is_within(base_dir, target_path):
    try:
        base = os.path.realpath(base_dir)
        target = os.path.realpath(target_path)

        if target == base:
            return False

        return os.path.commonpath([base, target]) == base
    except Exception:
        return False


def _safe_file_path(filename):
    if not filename or "\x00" in filename:
        return None

    if secure_join is not None:
        try:
            candidate = secure_join(FILES_DIR, filename)
            if candidate and _is_within(FILES_DIR, candidate):
                return candidate
        except Exception:
            pass

    try:
        candidate = os.path.join(FILES_DIR, filename)
        if _is_within(FILES_DIR, candidate):
            return candidate
    except Exception:
        return None

    return None


@app.route("/")
def main():
    return render_template("index.html")


@app.route("/view_file/", methods=["POST"])
def view_file():
    filename = request.form.get("file")
    file_path = _safe_file_path(filename)

    if not file_path or not os.path.isfile(file_path):
        abort(404)

    try:
        with open(file_path, "r", encoding="utf-8", errors="replace") as f:
            content = f.read()
    except Exception:
        abort(500)

    return render_template("view_file.html", content=content)


if __name__ == "__main__":
    app.run()
