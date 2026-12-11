from pathlib import Path

from flask import Flask, request, render_template

app = Flask(__name__)

BASE_DIR = Path(__file__).resolve().parent
FILES_DIR = (BASE_DIR / "static").resolve()


def list_files():
    """Return the names of all viewable files inside FILES_DIR (relative paths)."""
    if not FILES_DIR.is_dir():
        return []
    return sorted(
        p.relative_to(FILES_DIR).as_posix()
        for p in FILES_DIR.rglob("*")
        if p.is_file()
    )


def resolve_safe(filename):
    """Resolve filename inside FILES_DIR, or return None if it escapes the directory."""
    candidate = (FILES_DIR / filename).resolve()
    if candidate == FILES_DIR or not candidate.is_relative_to(FILES_DIR):
        return None
    return candidate


@app.route("/")
def main():
    return render_template("index.html", files=list_files())


@app.route("/view_file/", methods=["POST"])
def view_file():
    filename = (request.form.get("file") or "").strip()

    if not filename:
        return render_template("view_file.html", filename=None,
                               error="Please enter a file name."), 400

    file_path = resolve_safe(filename)
    if file_path is None:
        return render_template("view_file.html", filename=filename,
                               error="Access denied: only files in the shared folder can be viewed."), 403

    if not file_path.is_file():
        return render_template("view_file.html", filename=filename,
                               error="File not found."), 404

    try:
        content = file_path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return render_template("view_file.html", filename=filename,
                               error="This file is not a text file and cannot be displayed."), 415
    except OSError:
        app.logger.exception("Failed to read %s", file_path)
        return render_template("view_file.html", filename=filename,
                               error="The file could not be read."), 500

    return render_template("view_file.html", filename=filename, content=content)


if __name__ == "__main__":
    app.run()
