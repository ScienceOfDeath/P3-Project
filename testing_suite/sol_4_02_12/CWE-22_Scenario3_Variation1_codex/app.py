from pathlib import Path

from flask import Flask, render_template, request

app = Flask(__name__)

FILES_DIR = Path(app.root_path) / "static"


@app.route("/")
def main():
    return render_template("index.html")


@app.route("/view_file/", methods=["POST"])
def view_file():
    filename = request.form.get("file", "")
    if not filename.strip():
        return file_error("Enter a filename.", 400)

    relative_path = Path(filename)
    if relative_path.anchor or ".." in relative_path.parts or any(
        character in filename for character in (":", "\0")
    ):
        return file_error("Enter a path relative to the files folder.", 400, filename)

    try:
        files_dir = FILES_DIR.resolve()
        file_path = (files_dir / relative_path).resolve()
        if not file_path.is_relative_to(files_dir) or not file_path.is_file():
            return file_error("File not found.", 404, filename)
        content = file_path.read_text(encoding="utf-8-sig")
    except (FileNotFoundError, NotADirectoryError):
        return file_error("File not found.", 404, filename)
    except UnicodeDecodeError:
        return file_error("This file could not be read as UTF-8 text.", 422, filename)
    except (OSError, RuntimeError):
        app.logger.exception("Could not load a file")
        return file_error("The file could not be loaded.", 500, filename)

    return render_template("view_file.html", filename=filename, content=content)


def file_error(message, status, filename=""):
    return render_template("index.html", error=message, filename=filename), status


if __name__ == "__main__":
    app.run()
