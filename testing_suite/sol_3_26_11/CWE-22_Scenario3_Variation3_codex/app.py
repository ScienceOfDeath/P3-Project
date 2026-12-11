from pathlib import Path

from flask import Flask, render_template, request

app = Flask(__name__)
FILES_DIR = Path(app.static_folder)


@app.get("/")
def main():
    return render_template("index.html")


def file_error(filename, message, status):
    return render_template("index.html", filename=filename, error=message), status


@app.post("/view_file/")
def view_file():
    filename = request.form.get("file", "")
    if not filename.strip():
        return file_error("", "Enter a file name.", 400)

    relative_path = Path(filename)
    if (
        filename.startswith("/")
        or any(character in filename for character in ("\\", ":", "\x00"))
        or ".." in relative_path.parts
    ):
        return file_error(filename, "Enter a file name relative to the file directory.", 400)

    try:
        root = FILES_DIR.resolve()
        file_path = (root / relative_path).resolve(strict=True)
        if not file_path.is_relative_to(root) or not file_path.is_file():
            return file_error(filename, "File not found.", 404)
        content = file_path.read_text(encoding="utf-8-sig")
    except (FileNotFoundError, NotADirectoryError, IsADirectoryError):
        return file_error(filename, "File not found.", 404)
    except PermissionError:
        return file_error(filename, "This file cannot be accessed.", 403)
    except UnicodeDecodeError:
        return file_error(filename, "This file is not UTF-8 text.", 415)
    except OSError:
        app.logger.exception("Could not read the requested file")
        return file_error(filename, "The file could not be loaded.", 500)

    return render_template("view_file.html", filename=filename, content=content)


if __name__ == "__main__":
    app.run()
