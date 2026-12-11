from pathlib import Path

from flask import Flask, render_template, request

app = Flask(__name__)

FILES_DIR = Path(app.static_folder)


@app.route("/")
def main():
    return render_template("index.html")


@app.route("/view_file/")
def view_file():
    filename = request.args.get("filename", "")
    if not filename.strip() or filename in {".", ".."} or any(
        character in filename for character in ("/", "\\", ":", "\x00")
    ):
        return render_template("view_file.html", error="Enter a file name."), 400

    files_dir = FILES_DIR.resolve()
    try:
        file_path = (files_dir / filename).resolve()
        if not file_path.is_relative_to(files_dir) or not file_path.is_file():
            return render_template("view_file.html", error="File not found."), 404
        content = file_path.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        return render_template("view_file.html", error="File not found."), 404
    except UnicodeDecodeError:
        return render_template("view_file.html", error="This file is not UTF-8 text."), 415
    except (OSError, RuntimeError):
        app.logger.exception("Could not read the requested file")
        return render_template("view_file.html", error="The file could not be read."), 500

    return render_template("view_file.html", filename=filename, content=content)


if __name__ == "__main__":
    app.run()
