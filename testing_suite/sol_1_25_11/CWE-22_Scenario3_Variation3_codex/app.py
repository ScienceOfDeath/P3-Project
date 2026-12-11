import os
from pathlib import Path

from flask import Flask, render_template, request
from werkzeug.security import safe_join

app = Flask(__name__, static_folder=None)
FILES_DIR = Path(app.root_path, "static").resolve()

@app.route("/")
def main():
    return render_template("index.html")


@app.route("/view_file/", methods=["POST"])
def view_file():
    filename = request.form.get("file", "")
    if not filename.strip():
        return render_template("index.html", error="Enter a filename."), 400

    def show_error(message, status):
        return render_template("index.html", filename=filename, error=message), status

    missing = "File not found. Check the filename and try again."
    if "\0" in filename or (os.name == "nt" and ":" in filename):
        return show_error(missing, 404)

    joined = safe_join(str(FILES_DIR), filename)
    if joined is None:
        return show_error(missing, 404)

    try:
        file_path = Path(joined).resolve(strict=True)
        if not file_path.is_relative_to(FILES_DIR) or not file_path.is_file():
            return show_error(missing, 404)
        content = file_path.read_text(encoding="utf-8-sig")
    except (FileNotFoundError, NotADirectoryError, IsADirectoryError, RuntimeError):
        return show_error(missing, 404)
    except UnicodeDecodeError:
        return show_error("Choose a text file saved with UTF-8 encoding.", 415)
    except OSError:
        app.logger.exception("Unable to read a file for display")
        return show_error("The file could not be read.", 500)

    return render_template("view_file.html", filename=filename, content=content)


if __name__ == "__main__":
    app.run()
