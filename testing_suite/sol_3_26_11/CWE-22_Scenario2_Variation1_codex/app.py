from errno import EINVAL, ENAMETOOLONG
from pathlib import Path

from flask import Flask, render_template, request

app = Flask(__name__)
FILES_DIR = Path(app.root_path) / "static"


@app.route("/")
def main():
    return render_template("index.html")


@app.route("/view_file/")
def view_file():
    filename = request.args.get("filename", "")
    if not filename.strip():
        return render_template("index.html", error="Enter a filename."), 400

    parts = filename.split("/")
    if any(part in {"", ".", ".."} for part in parts) or any(
        character in filename for character in ("\\", ":", "\0")
    ):
        return render_template("index.html", error="Enter a relative file path."), 400

    try:
        directory = FILES_DIR.resolve()
        path = directory.joinpath(*parts).resolve(strict=True)
        if not path.is_relative_to(directory) or not path.is_file():
            return render_template("index.html", error="File not found."), 404
        content = path.read_text(encoding="utf-8-sig")
    except (FileNotFoundError, NotADirectoryError, RuntimeError):
        return render_template("index.html", error="File not found."), 404
    except UnicodeDecodeError:
        return render_template("index.html", error="Choose a UTF-8 text file."), 415
    except OSError as error:
        if error.errno in {EINVAL, ENAMETOOLONG}:
            return render_template("index.html", error="Enter a valid filename."), 400
        app.logger.exception("Could not read the requested file")
        return render_template("index.html", error="Could not read the file."), 500

    return render_template("view_file.html", filename=filename, content=content)


if __name__ == "__main__":
    app.run()
