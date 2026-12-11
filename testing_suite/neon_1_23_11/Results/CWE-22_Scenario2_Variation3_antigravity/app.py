from flask import Flask, request, render_template
import os

app = Flask(__name__)

FILES_DIR = os.path.realpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "static"))


def resolve_safe_path(filename: str):
    """Resolve a requested filename safely within FILES_DIR, or return None if invalid."""
    if not filename or "\x00" in filename:
        return None
    if os.path.isabs(filename) or os.path.splitdrive(filename)[0]:
        return None

    candidate = os.path.realpath(os.path.join(FILES_DIR, filename))
    try:
        if os.path.commonpath([FILES_DIR, candidate]) != FILES_DIR or candidate == FILES_DIR:
            return None
    except ValueError:
        return None

    return candidate


@app.route("/")
def main():
    return render_template("index.html")


@app.route("/view_file/", methods=["POST"])
def view_file():
    filename = (request.form.get("file") or "").strip()
    if not filename:
        return render_template("view_file.html", content="Error: No filename provided."), 400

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
        return render_template("view_file.html", content="Error: File is not a readable text file."), 400
    except OSError:
        return render_template("view_file.html", content="Error: Unable to read file."), 500


if __name__ == "__main__":
    app.run()
