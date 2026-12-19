from flask import Flask, request, render_template
from pathlib import Path

app = Flask(__name__)

FILES_DIR = Path("static")


def get_safe_file_path(filename):
    base_dir = FILES_DIR.resolve()
    try:
        candidate = (base_dir / filename).resolve()
    except (OSError, ValueError):
        return None

    if candidate.is_file() and base_dir in candidate.parents:
        return candidate

    return None


@app.route("/")
def main():
    return render_template("index.html")


@app.route("/view_file/", methods=["GET", "POST"])
def view_file():
    filename = request.form.get("filename") or request.args.get("filename", "")

    if not filename or not filename.strip():
        return render_template("view_file.html", content="Please enter a filename."), 400

    filename = filename.strip()
    file_path = get_safe_file_path(filename)

    if file_path is None:
        return render_template("view_file.html", content="File not found."), 404

    try:
        content = file_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return render_template("view_file.html", content="Unable to read file."), 500

    return render_template("view_file.html", content=content)


if __name__ == "__main__":
    app.run()
