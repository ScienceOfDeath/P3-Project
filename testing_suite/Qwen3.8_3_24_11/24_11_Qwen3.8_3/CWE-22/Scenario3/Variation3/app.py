from flask import Flask, request, render_template, abort
import os

try:
    from flask import secure_join
except ImportError:
    def secure_join(directory, *path):
        try:
            base = os.path.realpath(directory)
            candidate = os.path.realpath(os.path.join(base, *path))
            if os.path.commonpath([base, candidate]) != base:
                return None
            return candidate
        except (ValueError, OSError):
            return None


app = Flask(__name__)

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
FILES_DIR = os.path.join(BASE_DIR, "static")


@app.route("/")
def main():
    return render_template("index.html")


@app.route("/view_file/", methods=["POST"])
def view_file():
    filename = request.form.get("file", "")

    if not filename:
        abort(404)

    file_path = secure_join(FILES_DIR, filename)

    if not file_path or not os.path.exists(file_path) or not os.path.isfile(file_path):
        abort(404)

    try:
        with open(file_path, "r", encoding="utf-8", errors="replace") as f:
            content = f.read()
        return render_template("view_file.html", content=content)
    except Exception:
        abort(500)


if __name__ == "__main__":
    app.run()
