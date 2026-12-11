from flask import Flask, request, render_template, abort
import os

app = Flask(__name__)

# Only files inside this directory may be viewed.
FILES_DIR = os.path.realpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "static"))


def resolve_safe_path(filename):
    """Return the absolute path for `filename` inside FILES_DIR, or None if it
    is empty or escapes FILES_DIR (e.g. '../.env', absolute paths, symlinks)."""
    if not filename:
        return None
    candidate = os.path.realpath(os.path.join(FILES_DIR, filename))
    if os.path.commonpath([candidate, FILES_DIR]) != FILES_DIR:
        return None
    return candidate


@app.route("/")
def main():
    return render_template("index.html")


@app.route("/view_file/", methods=["POST"])
def view_file():
    filename = request.form.get("file", "").strip()
    file_path = resolve_safe_path(filename)

    if not file_path or not os.path.isfile(file_path):
        abort(404)

    try:
        with open(file_path, "r", encoding="utf-8") as f:
            content = f.read()
    except UnicodeDecodeError:
        abort(415)  # Not a text file
    except OSError:
        abort(500)

    return render_template("view_file.html", filename=filename, content=content)


if __name__ == "__main__":
    app.run()
