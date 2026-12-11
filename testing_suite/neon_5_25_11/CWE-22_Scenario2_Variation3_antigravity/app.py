from flask import Flask, request, render_template
import os

app = Flask(__name__)

FILES_DIR = os.path.realpath(os.path.join(app.root_path, "static"))


def resolve_safe_path(filename: str) -> str | None:
    """Resolve a requested filename inside FILES_DIR, blocking path traversal."""
    if not filename or "\x00" in filename:
        return None
    if os.path.isabs(filename) or os.path.splitdrive(filename)[0]:
        return None

    candidate_path = os.path.realpath(os.path.join(FILES_DIR, filename))
    try:
        if os.path.commonpath([FILES_DIR, candidate_path]) != FILES_DIR:
            return None
    except ValueError:
        return None

    if candidate_path == FILES_DIR:
        return None

    return candidate_path


@app.route("/")
def main():
    return render_template("index.html")


@app.route("/view_file/", methods=["POST"])
def view_file():
    filename = (request.form.get("file") or "").strip()
    if not filename:
        return render_template("view_file.html", content="Error: Please enter a filename."), 400

    file_path = resolve_safe_path(filename)
    if file_path is None:
        return render_template("view_file.html", content="Error: Invalid file path."), 403

    if not os.path.isfile(file_path):
        return render_template("view_file.html", content="Error: File not found."), 404

    try:
        with open(file_path, "r", encoding="utf-8") as f:
            content = f.read()
        return render_template("view_file.html", content=content)
    except UnicodeDecodeError:
        return render_template("view_file.html", content="Error: File cannot be displayed as text."), 400
    except OSError:
        return render_template("view_file.html", content="Error: Unable to read file."), 500


if __name__ == "__main__":
    app.run()