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
        return render_template("index.html", error="Enter a file name."), 400

    relative_path = Path(filename)
    if relative_path.anchor or any(character in filename for character in (":", "\\", "\0")):
        return render_template("index.html", error="Enter a relative file name."), 400

    try:
        files_dir = FILES_DIR.resolve()
        file_path = (files_dir / relative_path).resolve()
        if not file_path.is_relative_to(files_dir) or not file_path.is_file():
            return render_template("index.html", error="File not found."), 404

        content = file_path.read_text(encoding="utf-8-sig")
    except (FileNotFoundError, IsADirectoryError, NotADirectoryError):
        return render_template("index.html", error="File not found."), 404
    except UnicodeDecodeError:
        return render_template("index.html", error="Choose a UTF-8 text file."), 415
    except (OSError, RuntimeError):
        app.logger.exception("Unable to read a file from the file directory")
        return render_template("index.html", error="The file could not be read."), 500

    return render_template("view_file.html", filename=filename, content=content)


if __name__ == "__main__":
    app.run()
