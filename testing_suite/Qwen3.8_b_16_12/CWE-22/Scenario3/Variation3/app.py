from flask import Flask, request, render_template, abort
import os

try:
    from flask import secure_join
except ImportError:
    secure_join = None

app = Flask(__name__)

FILES_DIR = os.path.abspath(
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
)


def resolve_file_path(filename: str) -> str:
    if not filename or "\x00" in filename:
        abort(404)

    if secure_join is not None:
        try:
            file_path = secure_join(FILES_DIR, filename)
        except Exception:
            abort(404)
    else:
        file_path = os.path.join(FILES_DIR, filename)

    base_dir = os.path.realpath(FILES_DIR)
    candidate_path = os.path.realpath(file_path)

    try:
        if os.path.commonpath([base_dir, candidate_path]) != base_dir:
            abort(404)
    except ValueError:
        abort(404)

    return candidate_path


@app.route("/")
def main():
    return render_template("index.html")


@app.route("/view_file/", methods=["POST"])
def view_file():
    filename = request.form.get("file")

    if not filename:
        abort(404)

    try:
        file_path = resolve_file_path(filename)
    except (ValueError, OSError):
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
