from pathlib import Path

from flask import Flask, render_template, request
from werkzeug.security import safe_join

app = Flask(__name__)

FILES_DIR = (Path(app.root_path) / "static").resolve()


@app.route("/")
def main():
    return render_template("index.html")


@app.route("/view_file/", methods=["POST"])
def view_file():
    filename = request.form.get("file", "")
    if not filename.strip():
        return render_template(
            "index.html", filename=filename, error="Enter a file name."
        ), 400

    file_path = None
    if "\x00" not in filename and ":" not in filename:
        file_path = safe_join(str(FILES_DIR), filename)

    try:
        if file_path is None:
            raise FileNotFoundError
        path = Path(file_path).resolve()
        if not path.is_relative_to(FILES_DIR) or not path.is_file():
            raise FileNotFoundError
        content = path.read_text(encoding="utf-8-sig")
    except (FileNotFoundError, NotADirectoryError):
        return render_template("index.html", filename=filename, error="File not found."), 404
    except UnicodeDecodeError:
        return render_template(
            "index.html", filename=filename, error="This file is not valid UTF-8 text."
        ), 415
    except (OSError, RuntimeError):
        app.logger.exception("Could not load a file from the static directory")
        return render_template(
            "index.html", filename=filename, error="The file could not be read."
        ), 500

    return render_template("view_file.html", filename=filename, content=content)


if __name__ == "__main__":
    app.run()
